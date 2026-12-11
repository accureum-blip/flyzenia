"""Provider routing (blueprint §11.1) and resilient supplier calls.

resolve_providers() applies global, channel, tenant, partner-type, partner and
API-client settings. A provider disabled at any applicable scope is never
called, including as a fallback. call_provider() adds timeouts, a Redis circuit
breaker and health logging around every supplier call.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from redis.asyncio import Redis

from app.core.context import get_request_info
from app.core.db import Database, UnitOfWork
from app.core.logging import get_logger
from app.modules.provider_routing.performance import apply_performance
from app.modules.sales.context import SalesContext
from app.suppliers.base import FlightProvider, SupplierError, SupplierUnavailable
from app.suppliers.registry import build_provider

log = get_logger(__name__)

FAILURE_THRESHOLD = 5        # consecutive failures within the window
FAILURE_WINDOW_S = 60
OPEN_FOR_S = 30
SPECIFICITY = {"api_client": 5, "partner": 4, "partner_type": 3, "tenant": 2, "channel": 1}


@dataclass(frozen=True)
class ProviderConfig:
    id: UUID
    code: str
    name: str
    adapter: str
    timeout_ms: int
    priority: int


def applicable_scopes(ctx: SalesContext) -> list[tuple[str, str]]:
    scopes = [("channel", ctx.channel), ("tenant", str(ctx.tenant_id))]
    if ctx.partner_type:
        scopes.append(("partner_type", ctx.partner_type))
    if ctx.partner_id:
        scopes.append(("partner", str(ctx.partner_id)))
    if ctx.api_client_id:
        scopes.append(("api_client", str(ctx.api_client_id)))
    return scopes


def decide(settings: list[dict[str, Any]]) -> tuple[bool, int]:
    """Given the applicable settings of one provider: (eligible, priority)."""
    if not settings or any(not s["is_enabled"] for s in settings):
        return False, 0
    most_specific = max(settings, key=lambda s: SPECIFICITY[s["scope_type"]])
    return True, most_specific["priority"]


async def resolve_providers(uow: UnitOfWork, ctx: SalesContext, product: str = "flight") -> list[ProviderConfig]:
    scopes = applicable_scopes(ctx)
    async with uow.system():
        rows = (await uow.execute(
            """
            select p.id, p.code, p.name, p.adapter, p.timeout_ms,
                   s.scope_type::text as scope_type, s.is_enabled, s.priority
            from public.flight_api_providers p
            join public.provider_channel_settings s on s.provider_id = p.id
            where p.is_enabled and p.product = :product
              and (s.scope_type::text, s.scope_value) in
                  (select * from unnest(cast(:types as text[]), cast(:values as text[])))
            """,
            {"product": product, "types": [t for t, _ in scopes], "values": [v for _, v in scopes]},
        )).mappings().all()
    by_provider: dict[UUID, list[dict[str, Any]]] = {}
    for r in rows:
        by_provider.setdefault(r["id"], []).append(dict(r))
    result = []
    for settings in by_provider.values():
        eligible, priority = decide(settings)
        if eligible:
            s = settings[0]
            result.append(ProviderConfig(s["id"], s["code"], s["name"], s["adapter"], s["timeout_ms"], priority))
    return await apply_performance(uow, sorted(result, key=lambda p: (p.priority, p.code)))


async def provider_by_code(uow: UnitOfWork, code: str) -> ProviderConfig | None:
    async with uow.system():
        r = (await uow.execute(
            "select id, code, name, adapter, timeout_ms from public.flight_api_providers where code = :c",
            {"c": code})).first()
    return ProviderConfig(r.id, r.code, r.name, r.adapter, r.timeout_ms, 0) if r else None


class CircuitOpen(SupplierUnavailable):
    code = "circuit_open"


async def call_provider[T](
    db: Database,
    redis: Redis,
    config: ProviderConfig,
    operation: str,
    fn: Callable[[FlightProvider], Awaitable[T]],
) -> T:
    """Run one supplier operation with timeout, circuit breaker and health logging."""
    open_key, fail_key = f"cb:{config.code}:open", f"cb:{config.code}:failures"
    if await redis.exists(open_key):
        raise CircuitOpen(f"{config.code} temporarily disabled after repeated failures")

    provider = build_provider(config.adapter, config.code, redis)
    started = time.perf_counter()
    error: SupplierError | None = None
    try:
        return await asyncio.wait_for(fn(provider), timeout=config.timeout_ms / 1000)
    except TimeoutError as exc:
        error = SupplierUnavailable(f"{config.code} timed out after {config.timeout_ms} ms")
        raise error from exc
    except SupplierError as exc:
        error = exc
        raise
    finally:
        latency = int((time.perf_counter() - started) * 1000)
        if isinstance(error, SupplierUnavailable):
            failures = await redis.incr(fail_key)
            await redis.expire(fail_key, FAILURE_WINDOW_S)
            if failures >= FAILURE_THRESHOLD:
                await redis.set(open_key, "1", ex=OPEN_FOR_S)
                log.warning("circuit_opened", provider=config.code)
        elif error is None:
            await redis.delete(fail_key)
        await _log_health(db, config.id, operation, error, latency)


async def _log_health(db: Database, provider_id: UUID, operation: str, error: SupplierError | None,
                      latency_ms: int) -> None:
    # Separate short transaction so health is recorded even if the caller rolls back.
    try:
        async with db.unit_of_work(None) as uow:
            await uow.execute(
                """insert into public.provider_health_logs
                     (provider_id, operation, success, latency_ms, error_code, correlation_id)
                   values (:p, :op, :ok, :ms, :err, :cid)""",
                {"p": provider_id, "op": operation, "ok": error is None, "ms": latency_ms,
                 "err": error.code if error else None, "cid": get_request_info().correlation_id},
            )
    except Exception:
        log.exception("provider_health_log_failed")
