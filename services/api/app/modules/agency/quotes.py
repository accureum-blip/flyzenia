"""Quotes: a priced itinerary an agent offers a customer, turned into a booking later (blueprint §8.2).

The price in a quote is what the airline asked when it was made. Booking a quote always re-checks
availability and price with the supplier; if the cached offer has gone, the quote searches again
with its original criteria and looks for the same flights and fare.
"""

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import Request
from pydantic import ValidationError

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.money import round_money
from app.core.runtime import runtime
from app.modules.agency import listing
from app.modules.agency.access import Agent, require_agent, require_in_scope
from app.modules.agency.customers import get_customer_row
from app.modules.agency.schemas import QuoteCreate, QuoteOut, QuoteReprice, QuoteSend
from app.modules.notifications.service import queue_email
from app.modules.sales.context import SalesContext, resolve_sales_context
from app.modules.search.offers import load_offer
from app.modules.search.schemas import FlightSearchRequest, OfferOut
from app.modules.search.service import revalidate_offer, search_flights
from app.suppliers.base import SupplierOffer


def match_key(offer: SupplierOffer) -> str:
    """Same provider, fare brand and flights (carrier, number, departure) means the same product."""
    flights = ";".join(f"{s.carrier}{s.flight_number}@{s.departure_at.isoformat()}"
                       for j in offer.journeys for s in j.segments)
    return f"{offer.provider_code}|{offer.fare.brand}|{flights}"


async def create_quote(uow: UnitOfWork, request: Request, body: QuoteCreate) -> QuoteOut:
    agent = await require_agent(uow, "bookings.create")
    await require_in_scope(uow, "bookings.create", partner_id=agent.partner_id, branch_id=agent.branch_id,
                           team_id=agent.team_id)
    customer = await get_customer_row(uow, agent, body.customer_id)
    if customer.status != "active":
        raise Conflict("This customer profile is closed")
    ctx = await resolve_sales_context(uow, request)
    offer, _ = await revalidate_offer(uow, ctx, body.offer_id)
    if offer.criteria is None:
        raise Unprocessable("Search again before quoting this offer")
    public = offer.to_public()
    valid_until = datetime.now(UTC) + timedelta(hours=body.valid_hours)
    async with uow.system():
        quote_id = (await uow.execute(
            """insert into public.quotes (tenant_id, partner_id, branch_id, team_id, customer_id, created_by_user_id,
                                          search_criteria, offer, match_key, provider_code, currency, total_amount,
                                          valid_until, notes)
               values (:t, :p, :b, :tm, :c, :u, cast(:crit as jsonb), cast(:offer as jsonb), :mk, :pc, :cur, :tot,
                       :vu, :notes) returning id""",
            {"t": agent.tenant_id, "p": agent.partner_id, "b": agent.branch_id, "tm": agent.team_id,
             "c": body.customer_id, "u": agent.user_id, "crit": json.dumps(offer.criteria),
             "offer": public.model_dump_json(), "mk": match_key(offer.supplier),
             "pc": offer.supplier.provider_code, "cur": offer.price.currency, "tot": offer.price.total_amount,
             "vu": valid_until, "notes": body.notes})).scalar_one()
    await audit.record(uow, action="quote.created", resource_type="quote", resource_id=quote_id,
                       tenant_id=agent.tenant_id,
                       after={"customer_id": str(body.customer_id), "total": str(offer.price.total_amount),
                              "currency": offer.price.currency})
    return await get_quote(uow, quote_id, agent=agent)


async def _visible_quote(uow: UnitOfWork, agent: Agent, quote_id: UUID) -> Any:
    """The quote row, if the caller may see it (RLS) and it belongs to their partner."""
    row = (await uow.execute(
        f"""select q.*, {listing.QUOTE_STATUS_SQL} as effective_status from public.quotes q
            where q.id = :id and q.partner_id = :pid""", {"id": quote_id, "pid": agent.partner_id})).first()
    if row is None:
        raise NotFound("Quote not found")
    return row


async def get_quote(uow: UnitOfWork, quote_id: UUID, *, agent: Agent | None = None) -> QuoteOut:
    agent = agent or await require_agent(uow, "customers.read")
    q = await _visible_quote(uow, agent, quote_id)
    summary = (await listing.partner_quotes(uow, agent, quote_id=quote_id, limit=1))[0]
    return QuoteOut(**summary.model_dump(), offer=OfferOut(**q.offer), notes=q.notes, sent_at=q.sent_at,
                    sent_to=q.sent_to, can_book=q.effective_status in ("open", "sent"),
                    previous_total_amount=q.previous_total_amount, repriced_at=q.repriced_at)


def itinerary_text(offer: OfferOut) -> str:
    lines = []
    for j in offer.journeys:
        for s in j.segments:
            lines.append(f"  {s.carrier}{s.flight_number}  {s.origin} {s.departure_at:%a %d %b %Y %H:%M} → "
                         f"{s.destination} {s.arrival_at:%H:%M}  ({s.carrier_name}, {s.cabin})")
    fare = offer.fare
    lines.append(f"  Fare: {fare.brand}, {'refundable' if fare.refundable else 'non-refundable'}, "
                 f"{fare.checked_bags} checked bag(s)")
    return "\n".join(lines)


async def send_quote(uow: UnitOfWork, quote_id: UUID, body: QuoteSend) -> QuoteOut:
    agent = await require_agent(uow, "bookings.create")
    q = await _visible_quote(uow, agent, quote_id)
    if q.effective_status not in ("open", "sent"):
        raise Conflict(f"The quote is {q.effective_status}")
    customer = await get_customer_row(uow, agent, q.customer_id)
    email = body.email or customer.email
    if not email:
        raise Unprocessable("The customer has no email address; enter one to send the quote")
    offer = OfferOut(**q.offer)
    async with uow.system():
        await uow.execute("update public.quotes set status = 'sent', sent_at = now(), sent_to = :e where id = :id",
                          {"e": email, "id": quote_id})
    await queue_email(uow, tenant_id=agent.tenant_id, template="quote_sent", recipient=email, payload={
        "name": customer.full_name, "reference": q.reference, "agency": agent.partner_name,
        "itinerary": itinerary_text(offer), "total": str(round_money(q.total_amount, q.currency)),
        "currency": q.currency, "valid_until": f"{q.valid_until:%d %b %Y %H:%M} UTC",
        "notes": f"\n{q.notes}\n" if q.notes else "", "agent": agent.email or agent.partner_name,
    }, dedupe_key=f"quote:{quote_id}:sent:{datetime.now(UTC):%Y%m%dT%H%M%S%f}")
    await audit.record(uow, action="quote.sent", resource_type="quote", resource_id=quote_id,
                       tenant_id=agent.tenant_id, metadata={"to": email})
    return await get_quote(uow, quote_id, agent=agent)


async def reprice_quote(uow: UnitOfWork, request: Request, quote_id: UUID, body: QuoteReprice) -> QuoteOut:
    """Check the quote's flights and fare with the airline again and take the current price.

    If the price changed on a quote the customer already has, they are emailed the new price (unless
    notify is false). The quote keeps its validity; a quote whose flights have gone is left unchanged (409).
    """
    agent = await require_agent(uow, "bookings.create")
    q = await _visible_quote(uow, agent, quote_id)
    if q.effective_status not in ("open", "sent"):
        raise Conflict(f"The quote is {q.effective_status}", extra={"code": "quote_not_bookable"})
    ctx = await resolve_sales_context(uow, request)
    offer, _ = await revalidate_offer(uow, ctx, await current_offer_id(uow, ctx, q))
    if offer.price.currency != q.currency.strip():
        raise Conflict("The airline now prices these flights in another currency; quote them again",
                       extra={"code": "quote_unavailable"})
    new_total, old_total = offer.price.total_amount, q.total_amount
    changed = round_money(new_total, q.currency) != round_money(old_total, q.currency)
    async with uow.system():
        await uow.execute(
            """update public.quotes set offer = cast(:offer as jsonb), total_amount = :tot, repriced_at = now(),
                 previous_total_amount = case when :changed then :old else previous_total_amount end
               where id = :id""",
            {"offer": offer.to_public().model_dump_json(), "tot": new_total, "old": old_total,
             "changed": changed, "id": quote_id})
    emailed = None
    if changed and body.notify and q.status == "sent" and q.sent_to:
        customer = await get_customer_row(uow, agent, q.customer_id)
        await queue_email(uow, tenant_id=agent.tenant_id, template="quote_updated", recipient=q.sent_to, payload={
            "name": customer.full_name, "reference": q.reference, "agency": agent.partner_name,
            "itinerary": itinerary_text(offer.to_public()), "currency": q.currency,
            "previous_total": str(round_money(old_total, q.currency)),
            "total": str(round_money(new_total, q.currency)),
            "valid_until": f"{q.valid_until:%d %b %Y %H:%M} UTC", "agent": agent.email or agent.partner_name,
        }, dedupe_key=f"quote:{quote_id}:repriced:{datetime.now(UTC):%Y%m%dT%H%M%S%f}")
        emailed = q.sent_to
    await audit.record(uow, action="quote.repriced", resource_type="quote", resource_id=quote_id,
                       tenant_id=agent.tenant_id, before={"total": str(old_total)},
                       after={"total": str(new_total)}, metadata={"changed": changed, "emailed": emailed})
    return await get_quote(uow, quote_id, agent=agent)


async def cancel_quote(uow: UnitOfWork, quote_id: UUID) -> QuoteOut:
    agent = await require_agent(uow, "bookings.create")
    q = await _visible_quote(uow, agent, quote_id)
    if q.status not in ("open", "sent"):
        raise Conflict(f"The quote is {q.effective_status}")
    if q.created_by_user_id != agent.user_id:
        await require_in_scope(uow, "bookings.cancel", partner_id=q.partner_id, branch_id=q.branch_id,
                               team_id=q.team_id)
    async with uow.system():
        await uow.execute("update public.quotes set status = 'cancelled' where id = :id", {"id": quote_id})
    await audit.record(uow, action="quote.cancelled", resource_type="quote", resource_id=quote_id,
                       tenant_id=agent.tenant_id)
    return await get_quote(uow, quote_id, agent=agent)


async def bookable_quote(uow: UnitOfWork, agent: Agent, quote_id: UUID) -> Any:
    q = await _visible_quote(uow, agent, quote_id)
    if q.effective_status not in ("open", "sent"):
        raise Conflict(f"The quote is {q.effective_status}", extra={"code": "quote_not_bookable"})
    async with uow.system():  # one booking per quote, even under concurrent requests
        await uow.execute("select 1 from public.quotes where id = :id for update", {"id": quote_id})
        booked = (await uow.execute("select booking_id from public.quotes where id = :id",
                                    {"id": quote_id})).scalar_one()
    if booked is not None:
        raise Conflict("The quote has already been booked", extra={"code": "quote_not_bookable"})
    return q


async def current_offer_id(uow: UnitOfWork, ctx: SalesContext, q: Any) -> UUID:
    """The quote's offer if still cached, else the same flights and fare from a fresh search."""
    rt = runtime()
    try:
        offer = await load_offer(rt.redis, UUID(q.offer["id"]), ctx)
        return offer.id
    except NotFound:
        pass
    try:
        criteria = FlightSearchRequest(**q.search_criteria)
    except ValidationError as exc:
        raise Conflict("These flights can no longer be booked", extra={"code": "quote_unavailable"}) from exc
    results = await search_flights(uow, ctx, criteria)
    for public in results.offers:
        candidate = await load_offer(rt.redis, public.id, ctx)
        if match_key(candidate.supplier) == q.match_key:
            return candidate.id
    raise Conflict("These flights or this fare are no longer available", extra={"code": "quote_unavailable"})


async def mark_booked(uow: UnitOfWork, quote_id: UUID, booking_id: UUID) -> None:
    async with uow.system():
        await uow.execute("update public.quotes set status = 'booked', booking_id = :b where id = :id",
                          {"b": booking_id, "id": quote_id})
