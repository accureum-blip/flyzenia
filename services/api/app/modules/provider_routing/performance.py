"""Provider performance scoring and performance-based routing (blueprint §11.1, P7 "optimisation").

Every supplier call is logged in provider_health_logs (app.modules.provider_routing.service.call_provider). The
`providers.score` job turns the recent window into one row per provider in provider_scores:

* availability = calls that did not fail for technical reasons / calls. A supplier *rejecting* a request (sold out,
  offer gone) is a correct answer, not an outage, so it does not count against the provider.
* p95 latency, compared with the latency target: latency_factor = min(1, target / p95).
* score = 100 * (0.8 * availability + 0.2 * latency_factor); null while a provider has fewer than `min_calls` calls.
* status: unknown (too little data), paused (availability < pause_below), degraded (< degraded_below), healthy.
* price competitiveness (informational): of the itineraries offered by more than one provider in the window's
  searches, the share this provider won by being cheapest (search_requests.providers).
* look-to-book (informational): searches per booking made with this provider in the window.

In "performance" mode, routing (resolve_providers) skips paused providers, unless that would leave none, in which
case the best paused provider is kept, and ranks the rest by status, then score, then configured priority. In
"priority" mode (the default) scores are informational only. Explicit enable/disable settings always win: a
provider switched off for a scope is never called, whatever its score.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.jobs import job
from app.core.logging import get_logger
from app.core.runtime import runtime

log = get_logger(__name__)

# Supplier answers that are business outcomes, not failures of the integration.
REJECTION_CODES = ("supplier_rejected", "offer_not_found", "supplier_pending")
STATUS_RANK = {"healthy": 0, "unknown": 1, "degraded": 2, "paused": 3}


class Routable(Protocol):
    @property
    def id(self) -> UUID: ...
    @property
    def priority(self) -> int: ...
    @property
    def code(self) -> str: ...


@dataclass(frozen=True)
class RoutingSettings:
    mode: str = "priority"
    window_minutes: int = 60
    min_calls: int = 20
    pause_below: Decimal = Decimal("0.5")
    degraded_below: Decimal = Decimal("0.9")
    latency_target_ms: int = 3000


@dataclass(frozen=True)
class Score:
    provider_id: UUID
    calls: int
    search_calls: int
    search_success: Decimal | None
    book_calls: int
    book_success: Decimal | None
    success_rate: Decimal | None
    p95_latency_ms: int | None
    score: Decimal | None
    status: str
    contested_offers: int = 0
    price_wins: int = 0
    price_win_rate: Decimal | None = None
    bookings: int = 0
    look_to_book: Decimal | None = None


def _ratio(ok: int, total: int) -> Decimal | None:
    return (Decimal(ok) / Decimal(total)).quantize(Decimal("0.0001")) if total else None


def score_provider(provider_id: UUID, stats: dict[str, Any], s: RoutingSettings) -> Score:
    """Pure scoring of one provider's window statistics (calls, ok, search_calls, search_ok, book_calls, book_ok,
    p95_latency_ms)."""
    calls = int(stats.get("calls") or 0)
    rate = _ratio(int(stats.get("ok") or 0), calls)
    p95 = stats.get("p95_latency_ms")
    p95 = int(p95) if p95 is not None else None
    score: Decimal | None = None
    status = "unknown"
    if calls >= s.min_calls and rate is not None:
        latency_factor = min(Decimal(1), Decimal(s.latency_target_ms) / Decimal(max(p95 or 1, 1)))
        score = (Decimal(100) * (Decimal("0.8") * rate + Decimal("0.2") * latency_factor)).quantize(Decimal("0.01"))
        status = "paused" if rate < s.pause_below else "degraded" if rate < s.degraded_below else "healthy"
    return Score(
        provider_id=provider_id, calls=calls,
        search_calls=int(stats.get("search_calls") or 0),
        search_success=_ratio(int(stats.get("search_ok") or 0), int(stats.get("search_calls") or 0)),
        book_calls=int(stats.get("book_calls") or 0),
        book_success=_ratio(int(stats.get("book_ok") or 0), int(stats.get("book_calls") or 0)),
        success_rate=rate, p95_latency_ms=p95, score=score, status=status,
        contested_offers=int(stats.get("contested") or 0), price_wins=int(stats.get("won") or 0),
        price_win_rate=_ratio(int(stats.get("won") or 0), int(stats.get("contested") or 0)),
        bookings=int(stats.get("bookings") or 0),
        look_to_book=(Decimal(int(stats.get("search_calls") or 0)) / int(stats["bookings"])).quantize(Decimal("0.1"))
        if stats.get("bookings") else None)


def rank_providers[P: Routable](providers: list[P], scores: dict[UUID, tuple[str, Decimal | None]],
                                mode: str) -> list[P]:
    """Order (and in performance mode filter) providers that routing already found eligible.

    `providers` items need `id`, `priority` and `code` attributes and arrive sorted by (priority, code)."""
    if mode != "performance" or not providers:
        return providers

    def key(p: P) -> tuple[int, Decimal, int, str]:
        status, score = scores.get(p.id, ("unknown", None))
        return STATUS_RANK[status], -(score if score is not None else Decimal(-1)), p.priority, p.code

    ordered = sorted(providers, key=key)
    active = [p for p in ordered if scores.get(p.id, ("unknown", None))[0] != "paused"]
    return active or ordered[:1]


async def load_settings(uow: UnitOfWork) -> RoutingSettings:
    async with uow.system():
        r = (await uow.execute(
            """select mode, window_minutes, min_calls, pause_below, degraded_below, latency_target_ms
               from public.provider_routing_settings""")).first()
    return RoutingSettings(**r._mapping) if r else RoutingSettings()


async def apply_performance[P: Routable](uow: UnitOfWork, providers: list[P]) -> list[P]:
    settings = await load_settings(uow)
    if settings.mode != "performance" or len(providers) < 2:
        return providers
    async with uow.system():
        rows = (await uow.execute(
            "select provider_id, status, score from public.provider_scores where provider_id = any(:ids)",
            {"ids": [p.id for p in providers]})).all()
    return rank_providers(providers, {r.provider_id: (r.status, r.score) for r in rows}, settings.mode)


_STATS_SQL = """
    select p.id as provider_id,
           count(l.id) as calls,
           count(l.id) filter (where l.success or l.error_code = any(:rejections)) as ok,
           count(l.id) filter (where l.operation = 'search') as search_calls,
           count(l.id) filter (where l.operation = 'search' and (l.success or l.error_code = any(:rejections)))
             as search_ok,
           count(l.id) filter (where l.operation = 'book') as book_calls,
           count(l.id) filter (where l.operation = 'book' and (l.success or l.error_code = any(:rejections)))
             as book_ok,
           percentile_disc(0.95) within group (order by l.latency_ms) as p95_latency_ms,
           (select count(*) from public.bookings b where b.provider_id = p.id
              and b.created_at > now() - make_interval(mins => :window)) as bookings,
           (select coalesce(sum((x ->> 'contested')::int), 0) from public.search_requests s,
                   jsonb_array_elements(s.providers) x
             where s.created_at > now() - make_interval(mins => :window) and x ->> 'code' = p.code) as contested,
           (select coalesce(sum((x ->> 'won')::int), 0) from public.search_requests s,
                   jsonb_array_elements(s.providers) x
             where s.created_at > now() - make_interval(mins => :window) and x ->> 'code' = p.code) as won
    from public.flight_api_providers p
    left join public.provider_health_logs l
      on l.provider_id = p.id and l.occurred_at > now() - make_interval(mins => :window)
    group by p.id
"""


async def compute_scores(uow: UnitOfWork) -> list[Score]:
    settings = await load_settings(uow)
    async with uow.system():
        rows = (await uow.execute(_STATS_SQL, {"window": settings.window_minutes,
                                               "rejections": list(REJECTION_CODES)})).mappings().all()
        scores = [score_provider(r["provider_id"], dict(r), settings) for r in rows]
        for sc in scores:
            await uow.execute(
                """insert into public.provider_scores
                     (provider_id, window_minutes, calls, search_calls, search_success, book_calls, book_success,
                      success_rate, p95_latency_ms, score, status, computed_at, contested_offers, price_wins,
                      price_win_rate, bookings, look_to_book)
                   values (:provider_id, :window, :calls, :search_calls, :search_success, :book_calls, :book_success,
                           :success_rate, :p95_latency_ms, :score, :status, now(), :contested_offers, :price_wins,
                           :price_win_rate, :bookings, :look_to_book)
                   on conflict (provider_id) do update set
                     window_minutes = excluded.window_minutes, calls = excluded.calls,
                     search_calls = excluded.search_calls, search_success = excluded.search_success,
                     book_calls = excluded.book_calls, book_success = excluded.book_success,
                     success_rate = excluded.success_rate, p95_latency_ms = excluded.p95_latency_ms,
                     score = excluded.score, status = excluded.status, computed_at = excluded.computed_at,
                     contested_offers = excluded.contested_offers, price_wins = excluded.price_wins,
                     price_win_rate = excluded.price_win_rate, bookings = excluded.bookings,
                     look_to_book = excluded.look_to_book""",
                {**sc.__dict__, "window": settings.window_minutes})
    changed = [s for s in scores if s.status in ("paused", "degraded")]
    if changed:
        log.warning("providers_underperforming", providers={str(s.provider_id): s.status for s in changed})
    return scores


@job("providers.score")
async def score_job() -> int:
    async with runtime().db.unit_of_work(None) as uow:
        return len(await compute_scores(uow))

