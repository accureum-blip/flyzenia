"""Booking read models. These run in the caller's context, so RLS decides visibility."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.errors import NotFound
from app.modules.bookings.schemas import (
    BookingOut,
    BookingSummary,
    CommercialOut,
    HistoryOut,
    ItemOut,
    PartnerPricingOut,
    PassengerOut,
    PaymentOption,
    PaymentOut,
)

PAYABLE = {"pending_payment", "payment_failed"}
CANCELLABLE = {"confirmed", "ticketed", "pending_payment", "payment_failed"}

_SUMMARY_SQL = """
    select b.id, b.reference, b.status::text as status, b.sales_channel::text as sales_channel, b.currency,
           b.total_amount, i.origin, i.destination, i.departure_at, b.contact_email::text as contact_email,
           b.created_at,
           (select p.given_name || ' ' || p.family_name from public.booking_passengers p
             where p.booking_id = b.id order by p.sequence limit 1) as lead_passenger
    from public.bookings b
    left join public.booking_items i on i.booking_id = b.id and i.sequence = 1
"""


async def list_my_bookings(uow: UnitOfWork, limit: int = 50) -> list[BookingSummary]:
    assert uow.principal is not None
    rows = await uow.execute(
        _SUMMARY_SQL + """
        where b.booked_by_user_id = :uid
           or exists (select 1 from public.customers c where c.id = b.customer_id and c.user_id = :uid)
        order by b.created_at desc limit :limit""",
        {"uid": uow.principal.user_id, "limit": limit},
    )
    return [BookingSummary(**r._mapping) for r in rows]


async def list_bookings(uow: UnitOfWork, *, status: str | None, reference: str | None, channel: str | None,
                        before: datetime | None, limit: int) -> list[BookingSummary]:
    rows = await uow.execute(
        _SUMMARY_SQL + """
        where (cast(:status as text) is null or b.status::text = :status)
          and (cast(:ref as text) is null or b.reference = upper(:ref))
          and (cast(:channel as text) is null or b.sales_channel::text = :channel)
          and (cast(:before as timestamptz) is null or b.created_at < :before)
        order by b.created_at desc limit :limit""",
        {"status": status, "ref": reference, "channel": channel, "before": before, "limit": limit},
    )
    return [BookingSummary(**r._mapping) for r in rows]


async def get_booking(uow: UnitOfWork, booking_id: UUID) -> BookingOut:
    b = (await uow.execute(
        """select id, reference, status::text as status, sales_channel::text as sales_channel, tenant_id, currency,
                  total_amount, contact_email::text as contact_email, contact_phone, provider_code,
                  supplier_reference, offer_expires_at, created_at, confirmed_at, ticketed_at, cancelled_at,
                  cancellation_reason, failure_reason, supplier_refund_status::text as supplier_refund_status,
                  customer_refund_status::text as customer_refund_status, customer_refund_amount,
                  customer_id, partner_id, quote_id
           from public.bookings where id = :id""", {"id": booking_id})).first()
    if b is None:
        raise NotFound("Booking not found")

    items = [
        ItemOut(sequence=r.sequence, origin=r.origin, destination=r.destination, departure_at=r.departure_at,
                arrival_at=r.arrival_at, segments=r.details.get("segments", []),
                fare_brand=r.details.get("fare_brand"), refundable=r.details.get("refundable"))
        for r in await uow.execute(
            "select * from public.booking_items where booking_id = :id order by sequence", {"id": booking_id})
    ]
    passengers = [
        PassengerOut(
            id=r.id, passenger_type=r.passenger_type, title=r.title, given_name=r.given_name,
            family_name=r.family_name, date_of_birth=r.date_of_birth, document_type=r.document_type,
            document_number_masked=f"•••• {r.document_number_last4}" if r.document_number_last4 else None,
            ticket_number=r.ticket_number)
        for r in await uow.execute(
            """select p.id, p.passenger_type::text as passenger_type, p.title, p.given_name, p.family_name,
                      p.date_of_birth, p.document_type, p.document_number_last4,
                      (select t.ticket_number from public.booking_tickets t
                        where t.passenger_id = p.id order by t.issued_at desc limit 1) as ticket_number
               from public.booking_passengers p where p.booking_id = :id order by p.sequence""",
            {"id": booking_id})
    ]
    payments = [
        PaymentOut(**r._mapping)
        for r in await uow.execute(
            """select id, method::text as method, status::text as status, currency, amount, captured_amount,
                      refunded_amount, failure_code, failure_message, created_at
               from public.payments where booking_id = :id order by created_at""", {"id": booking_id})
    ]
    history = [
        HistoryOut(**r._mapping)
        for r in await uow.execute(
            """select from_status::text as from_status, to_status::text as to_status, occurred_at, reason
               from public.booking_status_history where booking_id = :id order by id""", {"id": booking_id})
    ]
    snap = (await uow.execute(
        """select supplier_currency, supplier_amount, fx_rate, base_amount, markup_amount, fees_amount,
                  total_amount, discount_amount, agency_markup_amount, commission_amount, applied_rules
           from public.booking_commercial_snapshots where booking_id = :id""", {"id": booking_id})).first()

    # Names for attribution: read as the backend once the caller has been shown the booking.
    async with uow.system():
        names = (await uow.execute(
            """select c.full_name as customer_name, br.name as branch_name, t.name as team_name,
                      coalesce(u.full_name, u.email::text) as booked_by_name
               from public.bookings b join public.customers c on c.id = b.customer_id
               left join public.b2b_branches br on br.id = b.branch_id
               left join public.b2b_teams t on t.id = b.team_id
               left join public.user_profiles u on u.id = b.booked_by_user_id
               where b.id = :id""", {"id": booking_id})).one()

    not_expired = b.offer_expires_at > datetime.now(UTC)
    can_pay = b.status in PAYABLE and not_expired
    partner_pricing, options = await _partner_view(uow, b, can_pay)
    return BookingOut(
        **b._mapping, **names._mapping, items=items, passengers=passengers, payments=payments, history=history,
        commercial=CommercialOut(**snap._mapping) if snap else None,
        can_pay=can_pay, can_cancel=b.status in CANCELLABLE,
        partner_pricing=partner_pricing, payment_options=options,
    )


METHOD_SETTING = {"card": "customer_payment", "wallet": "wallet", "credit": "credit"}


async def _partner_view(uow: UnitOfWork, b: Any, can_pay: bool) -> tuple[PartnerPricingOut | None, list[PaymentOption]]:
    """Net, agency markup and commission, and how the booking may be paid: for the booking's own partner only."""
    p = uow.principal
    if b.partner_id is None or p is None or p.partner_id != b.partner_id:
        if can_pay and b.partner_id is None:
            return None, [PaymentOption(method="card", amount=b.total_amount)]
        return None, []
    async with uow.system():
        row = (await uow.execute(
            """select s.total_amount - s.agency_markup_amount as net_amount, s.agency_markup_amount,
                      s.commission_amount, st.payment_methods,
                      (select e.status from public.b2b_earnings e
                        where e.booking_id = s.booking_id and e.kind = 'commission') as commission_status
               from public.booking_commercial_snapshots s
               join public.b2b_partner_settings st on st.partner_id = :p
               where s.booking_id = :id""", {"id": b.id, "p": b.partner_id})).first()
    if row is None:
        return None, []
    pricing = PartnerPricingOut(currency=b.currency, net_amount=row.net_amount,
                                agency_markup_amount=row.agency_markup_amount,
                                commission_amount=row.commission_amount, commission_status=row.commission_status)
    options = [PaymentOption(method=m, amount=b.total_amount if m == "card" else row.net_amount)
               for m in ("wallet", "credit", "card") if METHOD_SETTING[m] in row.payment_methods] if can_pay else []
    return pricing, options
