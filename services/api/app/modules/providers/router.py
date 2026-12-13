"""Flight API management (blueprint §7 'Flight API Management', §11.1)."""

import asyncio
import json
import time
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator

from app.core import audit
from app.core.auth import CurrentPrincipal
from app.core.crypto import decrypt_json, encrypt_json
from app.core.db import Uow
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.permissions import require_permission
from app.modules.provider_routing import performance
from app.modules.provider_routing.service import provider_by_id
from app.suppliers.base import SupplierError
from app.suppliers.registry import ADAPTERS, build_provider

router = APIRouter(prefix="/v1/admin/providers", tags=["admin"])


class ProviderSetting(BaseModel):
    id: UUID
    scope_type: str
    scope_value: str
    is_enabled: bool
    priority: int
    updated_at: datetime


class ProviderOut(BaseModel):
    id: UUID
    code: str
    name: str
    adapter: str
    adapter_name: str
    product: str
    is_enabled: bool
    timeout_ms: int
    environment: str
    connection: dict[str, Any] = Field(description="Non-secret connection settings")
    secrets_set: list[str] = Field(description="Names of the secrets stored for the active environment")
    settings: list[ProviderSetting]
    calls_24h: int
    success_rate_24h: float | None
    avg_latency_ms_24h: int | None
    circuit_open: bool


class ProviderPatch(BaseModel):
    is_enabled: bool | None = None
    timeout_ms: int | None = Field(None, ge=500, le=60000)


class SettingUpsert(BaseModel):
    scope_type: Literal["channel", "tenant", "partner_type", "partner", "api_client"]
    scope_value: str = Field(min_length=1, max_length=64)
    is_enabled: bool
    priority: int = Field(100, ge=0, le=10000)

    @model_validator(mode="after")
    def _check(self) -> "SettingUpsert":
        if self.scope_type == "channel" and self.scope_value not in ("b2c", "b2b", "white_label", "api"):
            raise ValueError("channel must be one of b2c, b2b, white_label, api")
        if self.scope_type in ("tenant", "partner", "api_client"):
            UUID(self.scope_value)
        return self


class RoutingSettingsOut(BaseModel):
    mode: Literal["priority", "performance"]
    window_minutes: int
    min_calls: int
    pause_below: Decimal
    degraded_below: Decimal
    latency_target_ms: int
    updated_at: datetime


class RoutingSettingsIn(BaseModel):
    mode: Literal["priority", "performance"]
    window_minutes: int = Field(60, ge=5, le=1440)
    min_calls: int = Field(20, ge=1, le=10000)
    pause_below: Decimal = Field(Decimal("0.5"), ge=0, le=1)
    degraded_below: Decimal = Field(Decimal("0.9"), ge=0, le=1)
    latency_target_ms: int = Field(3000, ge=100, le=60000)

    @model_validator(mode="after")
    def _check(self) -> "RoutingSettingsIn":
        if self.pause_below > self.degraded_below:
            raise ValueError("pause_below must not exceed degraded_below")
        return self


class ProviderScoreOut(BaseModel):
    provider_id: UUID
    code: str
    name: str
    is_enabled: bool
    calls: int
    search_calls: int
    search_success: Decimal | None
    book_calls: int
    book_success: Decimal | None
    success_rate: Decimal | None
    p95_latency_ms: int | None
    score: Decimal | None
    status: str
    computed_at: datetime | None
    contested_offers: int = Field(0, description="Itineraries also offered by another provider")
    price_wins: int = Field(0, description="Of those, how many this provider won by being cheapest")
    price_win_rate: Decimal | None = None
    bookings: int = 0
    look_to_book: Decimal | None = Field(None, description="Searches per booking in the window")


class ProviderPerformance(BaseModel):
    settings: RoutingSettingsOut
    scores: list[ProviderScoreOut]


async def _provider_out(uow: Uow, provider_id: UUID | None = None) -> list[ProviderOut]:
    from app.core.runtime import runtime

    rows = (await uow.execute(
        """
        select p.id, p.code, p.name, p.adapter, p.product, p.is_enabled, p.timeout_ms, p.environment,
               p.settings as connection,
               coalesce((select c.secret_keys from public.provider_credentials c
                         where c.provider_id = p.id and c.environment = p.environment), '{}') as secrets_set,
               coalesce(h.calls, 0) as calls_24h, h.success_rate as success_rate_24h,
               h.avg_latency as avg_latency_ms_24h,
               coalesce((select json_agg(json_build_object('id', s.id, 'scope_type', s.scope_type, 'scope_value',
                         s.scope_value, 'is_enabled', s.is_enabled, 'priority', s.priority, 'updated_at', s.updated_at)
                         order by s.scope_type, s.scope_value)
                         from public.provider_channel_settings s where s.provider_id = p.id), '[]') as settings
        from public.flight_api_providers p
        left join lateral (
          select count(*) as calls, round(avg(case when success then 1 else 0 end)::numeric, 4)::float as success_rate,
                 avg(latency_ms)::int as avg_latency
          from public.provider_health_logs l where l.provider_id = p.id and l.occurred_at > now() - interval '24 hours'
        ) h on true
        where cast(:id as uuid) is null or p.id = :id
        order by p.code
        """, {"id": provider_id})).mappings().all()
    redis = runtime().redis
    return [ProviderOut(**r, adapter_name=ADAPTERS[r["adapter"]].name if r["adapter"] in ADAPTERS else r["adapter"],
                        circuit_open=bool(await redis.exists(f"cb:{r['code']}:open"))) for r in rows]


@router.get("", response_model=list[ProviderOut], summary="Providers, routing settings and 24h health")
async def list_providers(principal: CurrentPrincipal, uow: Uow) -> list[ProviderOut]:
    await require_permission(uow, "providers.read")
    return await _provider_out(uow)


@router.patch("/{provider_id}", response_model=ProviderOut, summary="Global enable/disable, timeout")
async def patch_provider(provider_id: UUID, body: ProviderPatch, principal: CurrentPrincipal, uow: Uow) -> ProviderOut:
    await require_permission(uow, "providers.manage")
    before = await _provider_out(uow, provider_id)
    if not before:
        raise NotFound("Provider not found")
    changes = body.model_dump(exclude_none=True)
    if changes:
        async with uow.system():
            await uow.execute(
                "update public.flight_api_providers set is_enabled = coalesce(:e, is_enabled), "
                "timeout_ms = coalesce(:t, timeout_ms) where id = :id",
                {"id": provider_id, "e": body.is_enabled, "t": body.timeout_ms})
        await audit.record(uow, action="provider.updated", resource_type="flight_api_provider",
                           resource_id=provider_id, before={k: getattr(before[0], k) for k in changes},
                           after=changes)
    return (await _provider_out(uow, provider_id))[0]


@router.put("/{provider_id}/settings", response_model=ProviderOut,
            summary="Enable/disable a provider for a channel, tenant, partner type, partner or API client")
async def upsert_setting(provider_id: UUID, body: SettingUpsert, principal: CurrentPrincipal, uow: Uow) -> ProviderOut:
    await require_permission(uow, "providers.manage")
    if not await _provider_out(uow, provider_id):
        raise NotFound("Provider not found")
    async with uow.system():
        await uow.execute(
            """insert into public.provider_channel_settings
                 (provider_id, scope_type, scope_value, is_enabled, priority, updated_by)
               values (:p, cast(:st as public.provider_scope_type), :sv, :en, :pr, :by)
               on conflict (provider_id, scope_type, scope_value)
               do update set is_enabled = excluded.is_enabled, priority = excluded.priority,
                             updated_by = excluded.updated_by, brand_managed = false""",
            {"p": provider_id, "st": body.scope_type, "sv": body.scope_value, "en": body.is_enabled,
             "pr": body.priority, "by": principal.user_id})
    await audit.record(uow, action="provider.routing_changed", resource_type="flight_api_provider",
                       resource_id=provider_id, after=body.model_dump())
    return (await _provider_out(uow, provider_id))[0]


@router.delete("/{provider_id}/settings/{setting_id}", response_model=ProviderOut, summary="Remove a routing setting")
async def delete_setting(provider_id: UUID, setting_id: UUID, principal: CurrentPrincipal, uow: Uow) -> ProviderOut:
    await require_permission(uow, "providers.manage")
    async with uow.system():
        deleted = (await uow.execute(
            "delete from public.provider_channel_settings where id = :s and provider_id = :p "
            "returning scope_type::text as scope_type, scope_value, is_enabled",
            {"s": setting_id, "p": provider_id})).first()
    if deleted is None:
        raise NotFound("Setting not found")
    await audit.record(uow, action="provider.routing_removed", resource_type="flight_api_provider",
                       resource_id=provider_id, before=dict(deleted._mapping))
    return (await _provider_out(uow, provider_id))[0]


# ---------------------------------------------------------------- connections --
class AdapterFieldOut(BaseModel):
    key: str
    label: str
    kind: str
    required: bool
    default: str | None
    help: str | None
    options: list[str]


class AdapterOut(BaseModel):
    key: str
    name: str
    description: str
    fields: list[AdapterFieldOut]
    test_defaults: dict[str, str] = Field(description="Public sandbox values (pre-fill for test connections)")
    product: str = Field("flight", description="What connections of this adapter sell: flight, hotel, car, cruise")


class ConnectionCreate(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9_]{2,40}$")
    name: str = Field(min_length=2, max_length=80)
    adapter: str
    environment: Literal["test", "production"] = "test"
    timeout_ms: int = Field(20000, ge=500, le=60000)
    values: dict[str, Any] = Field(default_factory=dict, description="Connection settings and secrets")
    channels: list[Literal["b2c", "b2b", "white_label", "api"]] = Field(
        default_factory=list, description="Channels to route to this connection (priority 100)")
    is_enabled: bool = False


class ConnectionUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=80)
    environment: Literal["test", "production"] | None = None
    values: dict[str, Any] = Field(default_factory=dict,
                                   description="Changed values only; omitted or empty secrets are kept")


class ConnectionTestOut(BaseModel):
    ok: bool
    message: str
    latency_ms: int


class SupplierMessageOut(BaseModel):
    id: int
    type: str
    date: str
    comment: str
    supplier_order_id: str
    booking_id: UUID | None
    booking_reference: str | None
    old_segments: list[dict[str, str]]
    new_segments: list[dict[str, str]]


class MessageAck(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=100)


def _validate(adapter: str, values: dict[str, Any], existing_secrets: set[str], *, partial: bool) -> None:
    info = ADAPTERS.get(adapter)
    if info is None:
        raise Unprocessable(f"Unknown adapter '{adapter}'")
    for f in info.fields:
        v = values.get(f.key)
        blank = v in (None, "")
        if f.required and blank and not f.secret and (not partial or f.key in values):
            raise Unprocessable(f"{f.label} is required")
        if f.required and blank and f.secret and not partial and f.key not in existing_secrets:
            raise Unprocessable(f"{f.label} is required")
        if v not in (None, "") and f.kind == "number":
            try:
                int(v)
            except (TypeError, ValueError) as exc:
                raise Unprocessable(f"{f.label} must be a whole number") from exc
        if v not in (None, "") and f.kind == "url" and not str(v).startswith(("https://", "http://")):
            raise Unprocessable(f"{f.label} must be an http(s) URL")
        if v not in (None, "") and f.options and str(v) not in f.options:
            raise Unprocessable(f"{f.label} must be one of {', '.join(f.options)}")


async def _store_secrets(uow: Uow, provider_id: UUID, environment: str, secrets: dict[str, str],
                         user_id: UUID) -> None:
    async with uow.system():
        row = (await uow.execute(
            "select secret_ciphertext from public.provider_credentials where provider_id = :p and environment = :e",
            {"p": provider_id, "e": environment})).first()
        merged = {**(decrypt_json(row.secret_ciphertext) if row and row.secret_ciphertext else {}), **secrets}
        if not merged:
            return
        await uow.execute(
            """insert into public.provider_credentials
                 (provider_id, environment, secret_ciphertext, secret_keys, updated_by)
               values (:p, :e, :c, :k, :by)
               on conflict (provider_id, environment) do update
                 set secret_ciphertext = excluded.secret_ciphertext, secret_keys = excluded.secret_keys,
                     updated_by = excluded.updated_by, rotated_at = now()""",
            {"p": provider_id, "e": environment, "c": encrypt_json(merged), "k": sorted(merged), "by": user_id})


@router.get("/adapters", response_model=list[AdapterOut], summary="Supported API adapters and their settings")
async def list_adapters(principal: CurrentPrincipal, uow: Uow) -> list[AdapterOut]:
    await require_permission(uow, "providers.read")
    return [AdapterOut(key=a.key, name=a.name, description=a.description, test_defaults=dict(a.test_defaults),
                       product=a.product,
                       fields=[AdapterFieldOut(key=f.key, label=f.label, kind=f.kind, required=f.required,
                                               default=f.default, help=f.help, options=list(f.options))
                               for f in a.fields])
            for a in ADAPTERS.values()]


@router.post("", response_model=ProviderOut, status_code=201,
             summary="Add an API connection (credentials are encrypted; secrets are never returned)")
async def create_connection(body: ConnectionCreate, principal: CurrentPrincipal, uow: Uow) -> ProviderOut:
    await require_permission(uow, "providers.manage")
    _validate(body.adapter, body.values, set(), partial=False)
    settings, secrets = ADAPTERS[body.adapter].split(body.values)
    async with uow.system():
        if (await uow.execute("select 1 from public.flight_api_providers where code = :c", {"c": body.code})).first():
            raise Conflict(f"A connection with code '{body.code}' already exists")
        provider_id = (await uow.execute(
            """insert into public.flight_api_providers
                 (code, name, adapter, product, is_enabled, timeout_ms, settings, environment, created_by)
               values (:code, :name, :adapter, :product, :en, :t, cast(:settings as jsonb), :env, :by) returning id""",
            {"code": body.code, "name": body.name, "adapter": body.adapter, "product": ADAPTERS[body.adapter].product,
             "en": body.is_enabled,
             "t": body.timeout_ms, "settings": _json(settings), "env": body.environment,
             "by": principal.user_id})).scalar_one()
        for channel in body.channels:
            await uow.execute(
                """insert into public.provider_channel_settings
                     (provider_id, scope_type, scope_value, is_enabled, priority, updated_by)
                   values (:p, 'channel', :c, true, 100, :by)""",
                {"p": provider_id, "c": channel, "by": principal.user_id})
    await _store_secrets(uow, provider_id, body.environment, secrets, principal.user_id)
    await audit.record(uow, action="provider.created", resource_type="flight_api_provider", resource_id=provider_id,
                       after={"code": body.code, "adapter": body.adapter, "environment": body.environment,
                              "settings": settings, "secrets_set": sorted(secrets), "channels": body.channels})
    return (await _provider_out(uow, provider_id))[0]


@router.put("/{provider_id}/connection", response_model=ProviderOut,
            summary="Update connection settings or rotate credentials")
async def update_connection(provider_id: UUID, body: ConnectionUpdate, principal: CurrentPrincipal,
                            uow: Uow) -> ProviderOut:
    await require_permission(uow, "providers.manage")
    current = await _provider_out(uow, provider_id)
    if not current:
        raise NotFound("Provider not found")
    p = current[0]
    environment = body.environment or p.environment
    _validate(p.adapter, body.values, set(p.secrets_set), partial=True)
    settings, secrets = ADAPTERS[p.adapter].split(body.values)
    cleared = [k for k, v in body.values.items() if v in (None, "") and k in p.connection]
    merged = {k: v for k, v in {**p.connection, **settings}.items() if k not in cleared}
    async with uow.system():
        await uow.execute(
            """update public.flight_api_providers set name = coalesce(:name, name), environment = :env,
                 settings = cast(:settings as jsonb) where id = :id""",
            {"id": provider_id, "name": body.name, "env": environment, "settings": _json(merged)})
    await _store_secrets(uow, provider_id, environment, secrets, principal.user_id)
    await audit.record(uow, action="provider.connection_changed", resource_type="flight_api_provider",
                       resource_id=provider_id,
                       before={"environment": p.environment, "settings": p.connection},
                       after={"environment": environment, "settings": merged, "secrets_rotated": sorted(secrets)})
    return (await _provider_out(uow, provider_id))[0]


@router.post("/{provider_id}/test", response_model=ConnectionTestOut,
             summary="Test a connection with its saved settings (balance, or a small test search)")
async def test_connection(provider_id: UUID, principal: CurrentPrincipal, uow: Uow) -> ConnectionTestOut:
    from app.core.runtime import runtime

    await require_permission(uow, "providers.manage")
    config = await provider_by_id(uow, provider_id)
    if config is None:
        raise NotFound("Provider not found")
    provider = build_provider(config.adapter, config.code, runtime().redis, config.settings, config.secrets)
    started = time.perf_counter()
    try:
        message = await asyncio.wait_for(provider.check(), timeout=max(config.timeout_ms, 30000) / 1000)
        ok = True
    except TimeoutError:
        ok, message = False, "Timed out"
    except SupplierError as exc:
        ok, message = False, str(exc)
    latency = int((time.perf_counter() - started) * 1000)
    await audit.record(uow, action="provider.connection_tested", resource_type="flight_api_provider",
                       resource_id=provider_id, after={"ok": ok, "latency_ms": latency})
    return ConnectionTestOut(ok=ok, message=message, latency_ms=latency)


async def _messaging_provider(uow: Uow, provider_id: UUID) -> Any:
    from app.core.runtime import runtime

    config = await provider_by_id(uow, provider_id)
    if config is None:
        raise NotFound("Provider not found")
    provider = build_provider(config.adapter, config.code, runtime().redis, config.settings, config.secrets)
    if not hasattr(provider, "messages"):
        raise Unprocessable("This connection does not provide supplier messages")
    return config, provider


@router.get("/{provider_id}/messages", response_model=list[SupplierMessageOut],
            summary="Unread supplier messages: schedule changes, time-limit changes, comments")
async def list_messages(provider_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[SupplierMessageOut]:
    await require_permission(uow, "providers.manage")
    config, provider = await _messaging_provider(uow, provider_id)
    try:
        items = await provider.messages()
    except SupplierError as exc:
        raise Conflict(f"Supplier error: {exc}") from exc
    order_ids = sorted({m["book_id"] for m in items if m["book_id"]})
    async with uow.system():
        rows = (await uow.execute(
            """select id, reference, supplier_meta ->> 'book_id' as book_id from public.bookings
               where provider_code = :code and supplier_meta ->> 'book_id' = any(cast(:ids as text[]))""",
            {"code": config.code, "ids": order_ids})).mappings().all()
    by_order = {r["book_id"]: r for r in rows}
    return [SupplierMessageOut(id=m["id"], type=m["type"], date=m["date"], comment=m["comment"],
                               supplier_order_id=m["book_id"],
                               booking_id=by_order[m["book_id"]]["id"] if m["book_id"] in by_order else None,
                               booking_reference=by_order[m["book_id"]]["reference"]
                               if m["book_id"] in by_order else None,
                               old_segments=m["old_segments"], new_segments=m["new_segments"])
            for m in items]


@router.post("/{provider_id}/messages/ack", status_code=204, summary="Mark supplier messages as read")
async def ack_messages(provider_id: UUID, body: MessageAck, principal: CurrentPrincipal, uow: Uow) -> None:
    await require_permission(uow, "providers.manage")
    _, provider = await _messaging_provider(uow, provider_id)
    try:
        await provider.ack_messages(body.ids)
    except SupplierError as exc:
        raise Conflict(f"Supplier error: {exc}") from exc
    await audit.record(uow, action="provider.messages_acknowledged", resource_type="flight_api_provider",
                       resource_id=provider_id, after={"ids": body.ids})


def _json(value: dict[str, Any]) -> str:
    return json.dumps(value)


# ---------------------------------------------------------------- performance --
async def _performance(uow: Uow) -> ProviderPerformance:
    async with uow.system():
        st = (await uow.execute("select * from public.provider_routing_settings")).mappings().one()
        rows = (await uow.execute(
            """select p.id as provider_id, p.code, p.name, p.is_enabled, coalesce(s.calls, 0) as calls,
                      coalesce(s.search_calls, 0) as search_calls, s.search_success,
                      coalesce(s.book_calls, 0) as book_calls, s.book_success, s.success_rate, s.p95_latency_ms,
                      s.score, coalesce(s.status, 'unknown') as status, s.computed_at,
                      coalesce(s.contested_offers, 0) as contested_offers, coalesce(s.price_wins, 0) as price_wins,
                      s.price_win_rate, coalesce(s.bookings, 0) as bookings, s.look_to_book
               from public.flight_api_providers p left join public.provider_scores s on s.provider_id = p.id
               order by s.score desc nulls last, p.code""")).mappings().all()
    return ProviderPerformance(settings=RoutingSettingsOut(**st), scores=[ProviderScoreOut(**r) for r in rows])


@router.get("/performance", response_model=ProviderPerformance,
            summary="Routing mode and provider scores (availability, p95 latency) from recent health logs")
async def get_performance(principal: CurrentPrincipal, uow: Uow) -> ProviderPerformance:
    await require_permission(uow, "providers.read")
    return await _performance(uow)


@router.post("/performance/refresh", response_model=ProviderPerformance, summary="Recompute provider scores now")
async def refresh_performance(principal: CurrentPrincipal, uow: Uow) -> ProviderPerformance:
    await require_permission(uow, "providers.manage")
    await performance.compute_scores(uow)
    return await _performance(uow)


@router.put("/performance/mode", response_model=ProviderPerformance,
            summary="Routing mode: priority (configured order) or performance (pause weak providers, rank by score)")
async def put_performance_settings(body: RoutingSettingsIn, principal: CurrentPrincipal,
                                   uow: Uow) -> ProviderPerformance:
    await require_permission(uow, "providers.manage")
    async with uow.system():
        before = (await uow.execute("select * from public.provider_routing_settings")).mappings().one()
        await uow.execute(
            """update public.provider_routing_settings set mode = :mode, window_minutes = :window_minutes,
                 min_calls = :min_calls, pause_below = :pause_below, degraded_below = :degraded_below,
                 latency_target_ms = :latency_target_ms, updated_by = :by, updated_at = now()""",
            {**body.model_dump(), "by": principal.user_id})
    await audit.record(uow, action="provider.routing_mode_changed", resource_type="provider_routing_settings",
                       before={k: str(before[k]) for k in body.model_dump()},
                       after={k: str(v) for k, v in body.model_dump().items()})
    await performance.compute_scores(uow)
    return await _performance(uow)
