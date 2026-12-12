import asyncio
import json
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from app.core.db import UnitOfWork
from app.core.errors import Conflict
from app.core.logging import get_logger
from app.core.runtime import runtime
from app.modules.pricing.service import Pricer
from app.modules.provider_routing.service import (
    ProviderConfig,
    call_provider,
    provider_by_code,
    resolve_providers,
)
from app.modules.sales.context import SalesContext
from app.modules.search.offers import CachedOffer, load_offer, new_offer_id, save_offer
from app.modules.search.schemas import FlightSearchRequest, FlightSearchResponse, PricedOfferOut, ProviderResultOut
from app.suppliers.base import FlightSearchCriteria, SupplierError, SupplierOffer, SupplierRejected

log = get_logger(__name__)


def itinerary_key(offer: SupplierOffer) -> tuple[Any, ...]:
    """What a traveller would call "the same flight and fare", whichever provider sells it."""
    return (
        tuple((s.carrier, s.flight_number, s.departure_at.isoformat(), s.cabin)
              for j in offer.journeys for s in j.segments),
        offer.fare.brand, offer.fare.refundable, offer.fare.checked_bags,
        tuple(sorted((str(k), v) for k, v in offer.passengers.items())),
    )


def shows_source(uow: UnitOfWork, ctx: SalesContext) -> bool:
    """Supplier attribution is internal: platform staff and B2B agents see it, shoppers and API clients do not."""
    p = uow.principal
    return ctx.channel == "b2b" or (p is not None and p.is_platform_staff)


def dedupe[T](priced: list[tuple[int, SupplierOffer, Decimal, T]]) -> list[T]:
    """Keep one offer per itinerary: the cheapest, ties going to the better-ranked provider (lower rank).

    Items are (provider rank, supplier offer, customer total, payload); payloads are returned in input order."""
    best: dict[tuple[Any, ...], tuple[Decimal, int, int]] = {}
    for i, (rank, offer, total, _) in enumerate(priced):
        k = itinerary_key(offer)
        if k not in best or (total, rank) < best[k][:2]:
            best[k] = (total, rank, i)
    keep = {i for _, _, i in best.values()}
    return [payload for i, (_, _, _, payload) in enumerate(priced) if i in keep]


def price_competition(priced: list[tuple[int, SupplierOffer, Decimal, CachedOffer]],
                      kept: list[CachedOffer]) -> tuple[dict[UUID, int], dict[UUID, int]]:
    """For itineraries offered by more than one provider: per provider, how many it competed for and how many it
    won (its offer was the one shown). Feeds price competitiveness in provider scores."""
    by_itinerary: dict[tuple[Any, ...], set[UUID]] = {}
    for _, supplier_offer, _, offer in priced:
        by_itinerary.setdefault(itinerary_key(supplier_offer), set()).add(offer.provider_id)
    kept_by_itinerary = {itinerary_key(o.supplier): o.provider_id for o in kept}
    contested: dict[UUID, int] = {}
    wins: dict[UUID, int] = {}
    for k, provider_ids in by_itinerary.items():
        if len(provider_ids) < 2:
            continue
        for pid in provider_ids:
            contested[pid] = contested.get(pid, 0) + 1
        winner = kept_by_itinerary.get(k)
        if winner is not None:
            wins[winner] = wins.get(winner, 0) + 1
    return contested, wins


async def search_flights(uow: UnitOfWork, ctx: SalesContext, req: FlightSearchRequest, *,
                         marketing_channel_id: UUID | None = None) -> FlightSearchResponse:
    """Search every eligible provider. Identical itineraries offered by several providers are shown once."""
    rt = runtime()
    criteria = FlightSearchCriteria(**req.model_dump())
    providers = await resolve_providers(uow, ctx)

    results = await asyncio.gather(
        *[call_provider(rt.db, rt.redis, p, "search", lambda prov: prov.search(criteria)) for p in providers],
        return_exceptions=True,
    )
    per_provider: list[dict[str, Any]] = []
    offers_by_provider: list[tuple[ProviderConfig, SupplierOffer]] = []
    for config, result in zip(providers, results, strict=True):
        if isinstance(result, BaseException):
            if not isinstance(result, SupplierError):
                log.error("provider_search_crashed", provider=config.code, error=repr(result))
            per_provider.append({"code": config.code, "offers": 0, "error": type(result).__name__})
            continue
        per_provider.append({"code": config.code, "offers": len(result)})
        offers_by_provider.extend((config, o) for o in result)

    pricer = await Pricer.for_context(uow, ctx, {o.currency for _, o in offers_by_provider})
    rank = {p.id: i for i, p in enumerate(providers)}
    priced = []
    for config, supplier_offer in offers_by_provider:
        offer = CachedOffer(id=new_offer_id(), provider_id=config.id, supplier=supplier_offer,
                            price=pricer.price_offer(supplier_offer), tenant_id=ctx.tenant_id,
                            channel=ctx.channel, user_id=ctx.user_id, partner_id=ctx.partner_id,
                            criteria=req.model_dump(mode="json"), provider_name=config.name)
        priced.append((rank[config.id], supplier_offer, offer.price.total_amount, offer))
    cached = dedupe(priced)
    contested, wins = price_competition(priced, cached)
    for entry, config in zip(per_provider, providers, strict=True):
        entry["contested"] = contested.get(config.id, 0)
        entry["won"] = wins.get(config.id, 0)
    for offer in cached:
        await save_offer(rt.redis, offer, rt.settings.offer_ttl_seconds)
    cached.sort(key=lambda o: (o.price.total_amount, o.supplier.journeys[0].departure_at))

    search_id = uuid4()
    async with uow.system():
        await uow.execute(
            """insert into public.search_requests
                 (id, tenant_id, sales_channel, user_id, partner_id, criteria, providers, result_count,
                  api_client_id, marketing_channel_id)
               values (:id, :tenant, cast(:channel as public.sales_channel), :user, :partner,
                       cast(:criteria as jsonb), cast(:providers as jsonb), :n, :api_client, :marketing)""",
            {"id": search_id, "tenant": ctx.tenant_id, "channel": ctx.channel, "user": ctx.user_id,
             "api_client": ctx.api_client_id, "marketing": marketing_channel_id,
             "partner": ctx.partner_id, "criteria": req.model_dump_json(), "providers": json.dumps(per_provider),
             "n": len(cached)},
        )
    show = shows_source(uow, ctx)
    summary = None
    if show:
        shown = {p.code: sum(1 for o in cached if o.supplier.provider_code == p.code) for p in providers}
        summary = [ProviderResultOut(code=c.code, name=c.name, offers=r["offers"], shown=shown[c.code],
                                     error=r.get("error")) for c, r in zip(providers, per_provider, strict=True)]
    return FlightSearchResponse(
        search_id=search_id, currency=ctx.currency, offers=[o.to_public(show) for o in cached],
        providers_queried=len(providers), providers_failed=sum(1 for p in per_provider if "error" in p),
        providers=summary,
    )


async def revalidate_offer(uow: UnitOfWork, ctx: SalesContext, offer_id: UUID) -> tuple[CachedOffer, bool]:
    """Re-check availability and price with the supplier; returns (offer, price_changed)."""
    rt = runtime()
    offer = await load_offer(rt.redis, offer_id, ctx)
    config = await provider_by_code(uow, offer.supplier.provider_code)
    eligible = {p.id for p in await resolve_providers(uow, ctx)}
    if config is None or config.id not in eligible:
        raise Conflict("This offer is no longer available", extra={"code": "offer_unavailable"})
    try:
        fresh: SupplierOffer = await call_provider(rt.db, rt.redis, config, "price",
                                                   lambda prov: prov.price(offer.supplier.offer_ref))
    except SupplierRejected as exc:
        raise Conflict("This offer is no longer available", extra={"code": "offer_unavailable"}) from exc
    pricer = await Pricer.for_context(uow, ctx, {fresh.currency})
    repriced = CachedOffer(id=offer.id, provider_id=offer.provider_id, supplier=fresh,
                           price=pricer.price_offer(fresh), tenant_id=offer.tenant_id, channel=offer.channel,
                           user_id=offer.user_id, partner_id=offer.partner_id, criteria=offer.criteria,
                           provider_name=offer.provider_name)
    await save_offer(rt.redis, repriced, rt.settings.offer_ttl_seconds)
    return repriced, repriced.price.total_amount != offer.price.total_amount


def priced_offer_out(offer: CachedOffer, changed: bool, previous_total=None,
                     show_source: bool = False) -> PricedOfferOut:
    return PricedOfferOut(**offer.to_public(show_source).model_dump(), price_changed=changed,
                          previous_total=previous_total if changed else None)
