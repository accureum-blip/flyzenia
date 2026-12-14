"""Hotels, cars and cruises (docs/AGENCY_CRM.md, part D): search the suppliers enabled for the caller's channel,
price each offer with the product's own pricing rules, and book.

A booking is one bookings row with `product` set and one booking item holding the stay, rental or cabin; guests
are booking passengers. From there payment, supplier booking, vouchers (`ticket`), cancellation, refunds, the
ledger and agency earnings are the same as for flights.
"""

import asyncio
import json
from collections import Counter
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, Unauthenticated, Unprocessable
from app.core.logging import get_logger
from app.core.runtime import runtime
from app.modules.bookings import queries
from app.modules.bookings.schemas import BookingOut, PassengerIn
from app.modules.bookings.service import (
    PAYMENT_WINDOW,
    Attribution,
    insert_header,
    insert_passengers,
    insert_snapshot,
)
from app.modules.customers.service import ensure_self_customer, self_customer_id
from app.modules.customers.travellers import resolve_passengers, save_new_travellers
from app.modules.pricing.service import Pricer
from app.modules.products.offers import CachedProductOffer, load_offer, save_offer
from app.modules.products.schemas import (
    ProductBookingCreate,
    ProductPricedOfferOut,
    ProductSearchRequest,
    ProductSearchResponse,
)
from app.modules.promotions import service as promotions
from app.modules.provider_routing.service import call_product_provider, provider_by_code, resolve_providers
from app.modules.sales.context import SalesContext
from app.modules.search.service import shows_source
from app.suppliers.base import SupplierError, SupplierRejected
from app.suppliers.products import Product, ProductOffer, ProductSearchCriteria

log = get_logger(__name__)
# Used on results pages (grouping rooms, photos); not stored on the booking or printed on the voucher.
INTERNAL_FACTS = {"hotel_id", "image", "images"}


async def search(uow: UnitOfWork, ctx: SalesContext, product: Product,
                 req: ProductSearchRequest) -> ProductSearchResponse:
    rt = runtime()
    fields = req.model_dump()
    if product != "car" or fields["end_location"] == fields["location"]:
        fields["end_location"] = None    # one-way is for car rentals only
    criteria = ProductSearchCriteria(product=product, **fields)
    providers = await resolve_providers(uow, ctx, product)
    results = await asyncio.gather(
        *[call_product_provider(rt.db, rt.redis, p, "search", lambda prov: prov.search(criteria))
          for p in providers],
        return_exceptions=True,
    )
    per_provider: list[dict[str, Any]] = []
    found: list[tuple[Any, ProductOffer]] = []
    for config, result in zip(providers, results, strict=True):
        if isinstance(result, BaseException):
            if not isinstance(result, SupplierError):
                log.error("provider_search_crashed", provider=config.code, error=repr(result))
            per_provider.append({"code": config.code, "offers": 0, "error": type(result).__name__})
            continue
        per_provider.append({"code": config.code, "offers": len(result)})
        found.extend((config, o) for o in result if o.product == product)

    pricer = await Pricer.for_context(uow, ctx, {o.currency for _, o in found}, product)
    offers = [CachedProductOffer(id=uuid4(), provider_id=config.id, supplier=o, price=pricer.price_product(o),
                                 tenant_id=ctx.tenant_id, channel=ctx.channel, user_id=ctx.user_id,
                                 partner_id=ctx.partner_id, provider_name=config.name)
              for config, o in found]
    offers.sort(key=lambda o: (o.price.total_amount, o.supplier.name))
    for offer in offers:
        await save_offer(rt.redis, offer, rt.settings.offer_ttl_seconds)

    search_id = uuid4()
    async with uow.system():
        await uow.execute(
            """insert into public.search_requests
                 (id, tenant_id, sales_channel, user_id, partner_id, api_client_id, product, criteria, providers,
                  result_count)
               values (:id, :tenant, cast(:channel as public.sales_channel), :user, :partner, :api_client, :product,
                       cast(:criteria as jsonb), cast(:providers as jsonb), :n)""",
            {"id": search_id, "tenant": ctx.tenant_id, "channel": ctx.channel, "user": ctx.user_id,
             "partner": ctx.partner_id, "api_client": ctx.api_client_id, "product": product,
             "criteria": req.model_dump_json(), "providers": json.dumps(per_provider), "n": len(offers)})
    show = shows_source(uow, ctx)
    return ProductSearchResponse(
        search_id=search_id, product=product, currency=ctx.currency, offers=[o.to_public(show) for o in offers],
        providers_queried=len(providers), providers_failed=sum(1 for p in per_provider if "error" in p))


async def revalidate(uow: UnitOfWork, ctx: SalesContext, product: Product,
                     offer_id: UUID) -> tuple[CachedProductOffer, bool]:
    """Re-check availability and price with the supplier; returns (offer, price_changed)."""
    rt = runtime()
    offer = await load_offer(rt.redis, offer_id, ctx, product)
    config = await provider_by_code(uow, offer.supplier.provider_code)
    eligible = {p.id for p in await resolve_providers(uow, ctx, offer.supplier.product)}
    if config is None or config.id not in eligible:
        raise Conflict("This offer is no longer available", extra={"code": "offer_unavailable"})
    try:
        fresh = await call_product_provider(rt.db, rt.redis, config, "price",
                                            lambda prov: prov.price(offer.supplier.offer_ref))
    except SupplierRejected as exc:
        raise Conflict("This offer is no longer available", extra={"code": "offer_unavailable"}) from exc
    pricer = await Pricer.for_context(uow, ctx, {fresh.currency}, fresh.product)
    repriced = CachedProductOffer(id=offer.id, provider_id=offer.provider_id, supplier=fresh,
                                  price=pricer.price_product(fresh), tenant_id=offer.tenant_id,
                                  channel=offer.channel, user_id=offer.user_id, partner_id=offer.partner_id,
                                  provider_name=offer.provider_name)
    await save_offer(rt.redis, repriced, rt.settings.offer_ttl_seconds)
    return repriced, repriced.price.total_amount != offer.price.total_amount


def priced_out(offer: CachedProductOffer, changed: bool, previous: CachedProductOffer,
               show_source: bool) -> ProductPricedOfferOut:
    return ProductPricedOfferOut(**offer.to_public(show_source).model_dump(), price_changed=changed,
                                 previous_total=previous.price.total_amount if changed else None)


def check_guests(offer: CachedProductOffer, guests: list[PassengerIn]) -> None:
    wanted = Counter(g.passenger_type for g in guests)
    if dict(wanted) != dict(offer.supplier.guests):
        raise Unprocessable("Guests do not match the offer",
                            extra={"expected": dict(offer.supplier.guests), "received": dict(wanted)})


async def create_booking(uow: UnitOfWork, ctx: SalesContext, product: Product,
                         body: ProductBookingCreate) -> BookingOut:
    """A shopper (or brand staff on their own storefront) books for themselves; pay with POST
    /v1/bookings/{id}/payments as for flights."""
    if uow.principal is None:
        raise Unauthenticated("Sign in to book")
    if ctx.channel not in ("b2c", "white_label"):
        raise Forbidden("Hotels, cars and cruises are booked by shoppers on a storefront")
    offer, _ = await revalidate(uow, ctx, product, body.offer_id)
    guests = await resolve_passengers(uow, await self_customer_id(uow, ctx), body.guests)
    check_guests(offer, guests)
    promo = await promotions.apply(uow, ctx, promotions.product_trip(offer), body.promo_code,
                                   user_id=uow.principal.user_id, email=body.contact.email)
    total = offer.price.total_amount - (promo.amount if promo else 0)
    if total != body.expected_total:
        raise Conflict("The price has changed", extra={
            "code": "price_changed", "new_total": str(total), "currency": offer.price.currency})
    lead = next(g for g in guests if g.passenger_type == "adult")
    customer_id = await ensure_self_customer(uow, ctx, full_name=f"{lead.given_name} {lead.family_name}",
                                             email=body.contact.email, phone=body.contact.phone)
    if body.save_travellers:
        await save_new_travellers(uow, customer_id, [g for g in body.guests if isinstance(g, PassengerIn)])
    booking_id = await insert_product_booking(uow, ctx, offer, guests, body, customer_id, promo=promo)
    return await queries.get_booking(uow, booking_id)


async def insert_product_booking(uow: UnitOfWork, ctx: SalesContext, offer: CachedProductOffer,
                                 guests: list[PassengerIn], body: ProductBookingCreate, customer_id: UUID,
                                 who: Attribution | None = None, promo: promotions.Applied | None = None) -> UUID:
    """`promo` (the platform website only) comes off the price; on a cruise deposit, off the balance."""
    s, price = offer.supplier, offer.price
    dep = offer.deposit()
    total = price.total_amount - (promo.amount if promo else 0)
    expires_at = min(s.expires_at, datetime.now(UTC) + PAYMENT_WINDOW)
    details = {"name": s.name, "category": s.category, "location": s.location, "location_name": s.location_name,
               "end_location": s.end_location,
               "features": s.features, "cancellation_policy": s.cancellation_policy, "refundable": s.refundable,
               "facts": {k: v for k, v in s.details.items() if k not in INTERNAL_FACTS}, "guests": s.guests}
    async with uow.system():
        booking_id = await insert_header(
            uow, ctx, who or Attribution(), body.contact, customer_id, status="pending_payment",
            provider_id=offer.provider_id, provider_code=s.provider_code, offer_ref=s.offer_ref,
            currency=price.currency, total=total, expires_at=expires_at, product=s.product,
            deposit=dep[0] if dep else None, balance_due_at=dep[1] if dep else None)
        await uow.execute(
            """insert into public.booking_items
                 (booking_id, sequence, product_type, origin, destination, departure_at, arrival_at, details)
               values (:b, 1, :product, :loc, :dest, :start, :end, cast(:details as jsonb))""",
            {"b": booking_id, "product": s.product, "loc": s.location, "dest": s.drop_off, "start": s.start_at,
             "end": s.end_at, "details": json.dumps(details)})
        await insert_passengers(uow, booking_id, guests)
        await insert_snapshot(uow, ctx, booking_id, price, total, promo=promo)
        if promo:
            await promotions.record(uow, promo, booking_id, ctx.tenant_id,
                                    uow.principal.user_id if uow.principal else None, body.contact.email)
    await audit.record(uow, action="booking.created", resource_type="booking", resource_id=booking_id,
                       tenant_id=ctx.tenant_id,
                       after={"product": s.product, "total": str(total), "currency": price.currency,
                              "promotion": {"code": promo.code, "name": promo.name, "amount": str(promo.amount)}
                              if promo else None,
                              "channel": ctx.channel, "provider": s.provider_code, "name": s.name,
                              "status": "pending_payment", "deposit": str(dep[0]) if dep else None})
    return booking_id
