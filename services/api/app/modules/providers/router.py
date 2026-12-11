"""Flight API management (blueprint §7 'Flight API Management', §11.1)."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator

from app.core import audit
from app.core.auth import CurrentPrincipal
from app.core.db import Uow
from app.core.errors import NotFound
from app.core.permissions import require_permission
from app.modules.provider_routing import performance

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
    product: str
    is_enabled: bool
    timeout_ms: int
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


class ProviderPerformance(BaseModel):
    settings: RoutingSettingsOut
    scores: list[ProviderScoreOut]


async def _provider_out(uow: Uow, provider_id: UUID | None = None) -> list[ProviderOut]:
    from app.core.runtime import runtime

    rows = (await uow.execute(
        """
        select p.id, p.code, p.name, p.adapter, p.product, p.is_enabled, p.timeout_ms,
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
    return [ProviderOut(**r, circuit_open=bool(await redis.exists(f"cb:{r['code']}:open"))) for r in rows]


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
                             updated_by = excluded.updated_by""",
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


# ---------------------------------------------------------------- performance --
async def _performance(uow: Uow) -> ProviderPerformance:
    async with uow.system():
        st = (await uow.execute("select * from public.provider_routing_settings")).mappings().one()
        rows = (await uow.execute(
            """select p.id as provider_id, p.code, p.name, p.is_enabled, coalesce(s.calls, 0) as calls,
                      coalesce(s.search_calls, 0) as search_calls, s.search_success,
                      coalesce(s.book_calls, 0) as book_calls, s.book_success, s.success_rate, s.p95_latency_ms,
                      s.score, coalesce(s.status, 'unknown') as status, s.computed_at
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
