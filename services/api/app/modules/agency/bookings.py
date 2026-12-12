"""B2B bookings made by partner users for their customers (blueprint §8.2, §9.2)."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.core.money import round_money
from app.modules.agency import listing, quotes
from app.modules.agency.access import Agent, load_agent, require_agent
from app.modules.agency.customers import get_customer_row
from app.modules.agency.schemas import (
    DashboardOut,
    ItinerarySend,
    PartnerBookingCreate,
)
from app.modules.bookings import queries
from app.modules.bookings.schemas import BookingOut, ContactIn, PassengerIn
from app.modules.bookings.service import Attribution, check_passengers, check_price, insert_booking
from app.modules.customers.travellers import resolve_passengers, save_new_travellers
from app.modules.notifications.service import queue_email
from app.modules.sales.context import resolve_sales_context
from app.modules.search.service import revalidate_offer


async def _check_limits(uow: UnitOfWork, agent: Agent, total: Decimal, currency: str) -> None:
    await check_account_limits(uow, agent.partner_id, agent.max_booking_amount, agent.daily_booking_limit,
                               total, currency)


async def check_account_limits(uow: UnitOfWork, partner_id: UUID, max_amount: Decimal | None,
                               daily_limit: int | None, total: Decimal, currency: str) -> None:
    """The partner's per-booking and per-day limits (shared by agents, corporate trips and API clients)."""
    if max_amount is not None and total > max_amount:
        raise Unprocessable(
            f"This booking is above your account's limit of {round_money(max_amount, currency)} "
            f"{currency}", extra={"code": "booking_limit"})
    if daily_limit is not None:
        async with uow.system():
            # Serialise concurrent bookings of one partner while counting.
            await uow.execute("select 1 from public.b2b_partners where id = :p for update", {"p": partner_id})
            today = (await uow.execute(
                "select count(*) from public.bookings where partner_id = :p and created_at >= date_trunc('day', now())",
                {"p": partner_id})).scalar_one()
        if today >= daily_limit:
            raise Conflict(f"Your account's limit of {daily_limit} bookings per day is reached",
                           extra={"code": "daily_limit"})


async def create_partner_booking(uow: UnitOfWork, request: Request, body: PartnerBookingCreate) -> BookingOut:
    agent = await require_agent(uow, "bookings.create")
    scope_type, scope_id = agent.booking_scope
    if not await uow.has_permission("bookings.create", scope_type, scope_id):
        raise Forbidden("Missing permission 'bookings.create'")
    ctx = await resolve_sales_context(uow, request)

    quote = None
    if body.quote_id is not None:
        quote = await quotes.bookable_quote(uow, agent, body.quote_id)
        customer_id: UUID = quote.customer_id
        offer_id = await quotes.current_offer_id(uow, ctx, quote)
    else:
        assert body.customer_id is not None and body.offer_id is not None
        customer_id, offer_id = body.customer_id, body.offer_id

    customer = await get_customer_row(uow, agent, customer_id)
    if customer.status != "active":
        raise Conflict("This customer profile is closed")

    offer, _ = await revalidate_offer(uow, ctx, offer_id)
    check_price(offer, body.expected_total)
    passengers = await resolve_passengers(uow, customer_id, body.passengers)
    check_passengers(offer, passengers)
    await _check_limits(uow, agent, offer.price.total_amount, offer.price.currency)

    contact = body.contact
    if contact is None:
        if not customer.email:
            raise Unprocessable("The customer has no email address; give a contact email for the booking")
        contact = ContactIn(email=customer.email, phone=customer.phone)

    if body.save_travellers:
        await save_new_travellers(uow, customer_id, [e for e in body.passengers if isinstance(e, PassengerIn)])

    booking_id = await insert_booking(uow, ctx, offer, passengers, contact, customer_id, Attribution(
        partner_id=agent.partner_id, parent_partner_id=agent.parent_partner_id,
        organisation_id=agent.organisation_id, branch_id=agent.branch_id, team_id=agent.team_id,
        quote_id=quote.id if quote is not None else None,
        downstream_reference=(body.downstream_reference or "").strip() or None))
    if quote is not None:
        await quotes.mark_booked(uow, quote.id, booking_id)
    return await queries.get_booking(uow, booking_id)


async def send_itinerary(uow: UnitOfWork, booking_id: UUID, body: ItinerarySend) -> BookingOut:
    agent = await load_agent(uow)
    booking = await queries.get_booking(uow, booking_id)  # RLS: only bookings the caller may see
    if booking.partner_id != agent.partner_id:
        raise NotFound("Booking not found")
    if booking.status not in ("confirmed", "ticketed"):
        raise Conflict("An itinerary can be sent once the booking is confirmed")
    email = body.email or booking.contact_email
    lines = []
    for item in booking.items:
        for s in item.segments:
            lines.append(f"  {s.carrier}{s.flight_number}  {s.origin} {s.departure_at:%a %d %b %Y %H:%M} → "
                         f"{s.destination} {s.arrival_at:%H:%M}")
    for p in booking.passengers:
        lines.append(f"  {p.given_name} {p.family_name}" + (f" — e-ticket {p.ticket_number}" if p.ticket_number
                                                             else ""))
    await queue_email(uow, tenant_id=agent.tenant_id, template="booking_itinerary", recipient=email, payload={
        "name": booking.customer_name or email, "reference": booking.reference, "agency": agent.partner_name,
        "airline_reference": booking.supplier_reference or "pending", "itinerary": "\n".join(lines),
    }, dedupe_key=f"booking:{booking_id}:itinerary:{datetime.now(UTC):%Y%m%dT%H%M%S%f}")
    await audit.record(uow, action="booking.itinerary_sent", resource_type="booking", resource_id=booking_id,
                       tenant_id=agent.tenant_id, metadata={"to": email})
    return booking


async def dashboard(uow: UnitOfWork) -> DashboardOut:
    agent = await load_agent(uow)
    # Counts run in the caller's context, so they cover exactly the bookings the caller may see.
    row = (await uow.execute(
        """select
             count(*) filter (where created_at >= date_trunc('month', now())) as bookings_this_month,
             coalesce(sum(total_amount) filter (where created_at >= date_trunc('month', now())
                      and status in ('confirmed', 'ticketed')), 0) as sales_this_month,
             count(*) filter (where status in ('pending_payment', 'payment_failed')) as awaiting_payment,
             count(*) filter (where status in ('payment_authorised', 'supplier_booking', 'cancel_requested'))
               as in_progress
           from public.bookings where partner_id = :p""", {"p": agent.partner_id})).one()
    open_quotes = (await uow.execute(
        f"select count(*) from public.quotes q where q.partner_id = :p and {listing.QUOTE_STATUS_SQL} in "
        "('open', 'sent')", {"p": agent.partner_id})).scalar_one()
    async with uow.system():
        customers = (await uow.execute(
            "select count(*) from public.customers where owner_partner_id = :p and status = 'active'",
            {"p": agent.partner_id})).scalar_one()
    if await uow.has_permission("bookings.read", "partner", agent.partner_id):
        label = f"All of {agent.partner_name}"
    elif agent.branch_id and await uow.has_permission("bookings.read", "branch", agent.branch_id):
        label = "Your branch"
    elif agent.team_id and await uow.has_permission("bookings.read", "team", agent.team_id):
        label = "Your team"
    else:
        label = "Your own bookings"
    return DashboardOut(
        currency=agent.currency, bookings_this_month=row.bookings_this_month, sales_this_month=row.sales_this_month,
        awaiting_payment=row.awaiting_payment, in_progress=row.in_progress, open_quotes=open_quotes,
        customers=customers, recent_bookings=await listing.partner_bookings(uow, agent, limit=8), scope_label=label)
