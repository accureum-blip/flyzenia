"""Booking read models. These run in the caller's context, so RLS decides visibility."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.errors import NotFound
from app.core.money import round_money
from app.modules.bookings.schemas import (
    BookingDepositOut,
    BookingOut,
    BookingSummary,
    CommercialOut,
    CorporateTripOut,
    CostAllocationOut,
    ExtraOut,
    HistoryOut,
    ItemOut,
    PartnerPricingOut,
    PassengerOut,
    PaymentOption,
    PaymentOut,
    ScheduleChangeOut,
    StayOut,
)

# Photos are for results pages; bookings made before they were kept off the booking may still have them.
RESULT_ONLY_FACTS = {"image", "images"}

PAYABLE = {"pending_payment", "payment_failed"}
CANCELLABLE = {"confirmed", "ticketed", "pending_payment", "payment_failed", "pending_approval"}

_SUMMARY_SQL = """
    select b.id, b.reference, b.status::text as status, b.sales_channel::text as sales_channel, b.currency,
           b.total_amount, b.product, i.details ->> 'name' as title, i.origin, i.destination, i.departure_at,
           b.contact_email::text as contact_email,
           b.created_at, b.supplier_reference,
           (select max(coalesce(x.arrival_at, x.departure_at)) from public.booking_items x
             where x.booking_id = b.id) as ends_at,
           (select count(*) from public.booking_passengers p where p.booking_id = b.id)::int as travellers,
           exists (select 1 from public.payments pm where pm.booking_id = b.id and pm.captured_amount > 0) as paid,
           case when b.deposit_amount is not null and b.balance_paid_at is null and b.status = 'confirmed'
                then b.balance_due_at end as balance_due_at,
           -- visible only to users with providers.read (RLS on flight_api_providers); null for everyone else
           (select f.name from public.flight_api_providers f where f.code = b.provider_code) as provider_name,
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
                        before: datetime | None, limit: int, balance: str | None = None) -> list[BookingSummary]:
    rows = await uow.execute(
        _SUMMARY_SQL + """
        where (cast(:status as text) is null or b.status::text = :status)
          and (cast(:balance as text) is null
               or (b.deposit_amount is not null and b.balance_paid_at is null and b.status = 'confirmed'
                   and (:balance = 'due' or b.balance_due_at < now())))
          and (cast(:ref as text) is null or b.reference = upper(:ref))
          and (cast(:channel as text) is null or b.sales_channel::text = :channel)
          and (cast(:before as timestamptz) is null or b.created_at < :before)
        order by b.created_at desc limit :limit""",
        {"status": status, "ref": reference, "channel": channel, "before": before, "limit": limit,
         "balance": balance},
    )
    return [BookingSummary(**r._mapping) for r in rows]


async def get_booking(uow: UnitOfWork, booking_id: UUID) -> BookingOut:
    b = (await uow.execute(
        """select id, reference, status::text as status, sales_channel::text as sales_channel, tenant_id, product,
                  currency,
                  total_amount, contact_email::text as contact_email, contact_phone, provider_code,
                  (select f.name from public.flight_api_providers f where f.code = provider_code) as provider_name,
                  supplier_reference, offer_expires_at, created_at, confirmed_at, ticketed_at, cancelled_at,
                  cancellation_reason, failure_reason, supplier_refund_status::text as supplier_refund_status,
                  customer_refund_status::text as customer_refund_status, customer_refund_amount,
                  customer_id, partner_id, quote_id, corporate_employee_id, downstream_reference,
                  deposit_amount, balance_due_at, balance_paid_at
           from public.bookings where id = :id""", {"id": booking_id})).first()
    if b is None:
        raise NotFound("Booking not found")

    items = [
        ItemOut(sequence=r.sequence, product_type=r.product_type, origin=r.origin, destination=r.destination,
                departure_at=r.departure_at, arrival_at=r.arrival_at, segments=r.details.get("segments", []),
                fare_brand=r.details.get("fare_brand"), refundable=r.details.get("refundable"),
                stay=StayOut(**{k: r.details.get(k) for k in ("name", "category", "location", "location_name",
                                                         "end_location")},
                             features=r.details.get("features", []),
                             cancellation_policy=r.details.get("cancellation_policy"),
                             facts={k: v for k, v in r.details.get("facts", {}).items() if k not in RESULT_ONLY_FACTS})
            if r.product_type != "flight" else None)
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
    extras = [
        ExtraOut(**r._mapping)
        for r in await uow.execute(
            """select x.kind, x.passenger_id, x.description, x.journey_index, x.segment_index, x.seat, x.quantity,
                      x.currency, x.amount
               from public.booking_extras x join public.booking_passengers p on p.id = x.passenger_id
               where x.booking_id = :id
               order by p.sequence, x.journey_index nulls first, x.segment_index nulls first, x.kind""",
            {"id": booking_id})
    ]
    schedule_changes = [
        ScheduleChangeOut(
            id=r.id, status=r.status, removed=r.removed, added=r.added, detected_at=r.detected_at,
            resolved_at=r.resolved_at,
            can_accept=r.status == "pending" and b.status in ("confirmed", "ticketed")
            and (not r.available_actions or "accept" in r.available_actions))
        for r in await uow.execute(
            """select id, status, removed, added, available_actions, detected_at, resolved_at
               from public.booking_schedule_changes where booking_id = :id order by detected_at desc""",
            {"id": booking_id})
    ]
    payments = [
        PaymentOut(**r._mapping)
        for r in await uow.execute(
            """select id, method::text as method, status::text as status, currency, amount, captured_amount,
                      refunded_amount, failure_code, failure_message, created_at, purpose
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
                  total_amount, discount_amount, agency_markup_amount, commission_amount, applied_rules,
                  reseller_markup_amount, extras_amount
           from public.booking_commercial_snapshots where booking_id = :id""", {"id": booking_id})).first()

    # Names for attribution: read as the backend once the caller has been shown the booking.
    async with uow.system():
        names = (await uow.execute(
            """select c.full_name as customer_name, br.name as branch_name, t.name as team_name,
                      coalesce(u.full_name, u.email::text) as booked_by_name,
                      s.promotion_code as promotion, coalesce(s.promo_discount_amount, 0) as promo_discount_amount
               from public.bookings b join public.customers c on c.id = b.customer_id
               left join public.booking_commercial_snapshots s on s.booking_id = b.id
               left join public.b2b_branches br on br.id = b.branch_id
               left join public.b2b_teams t on t.id = b.team_id
               left join public.user_profiles u on u.id = b.booked_by_user_id
               where b.id = :id""", {"id": booking_id})).one()

    not_expired = b.offer_expires_at > datetime.now(UTC)
    can_pay = b.status in PAYABLE and not_expired
    partner_pricing, options = await _partner_view(uow, b, can_pay)
    corporate = await _corporate_view(uow, b) if b.corporate_employee_id else None
    deposit = None
    if b.deposit_amount is not None:
        deposit = BookingDepositOut(amount=round_money(b.deposit_amount, b.currency),
                                    balance_amount=round_money(b.total_amount - b.deposit_amount, b.currency),
                                    balance_due_at=b.balance_due_at, balance_paid_at=b.balance_paid_at,
                                    overdue=b.balance_paid_at is None and b.balance_due_at < datetime.now(UTC)
                                    and b.status == "confirmed")
    can_pay_balance = (deposit is not None and deposit.balance_paid_at is None and b.status == "confirmed"
                       and any(p.purpose == "deposit" and p.status == "captured" for p in payments))
    hidden = {"corporate_employee_id", "deposit_amount", "balance_due_at", "balance_paid_at"}
    fields = {k: v for k, v in b._mapping.items() if k not in hidden}
    return BookingOut(
        **fields, **names._mapping, corporate=corporate, items=items, passengers=passengers, extras=extras,
        schedule_changes=schedule_changes,
        payments=payments,
        history=history,
        commercial=CommercialOut(**snap._mapping) if snap else None,
        can_pay=can_pay, can_cancel=b.status in CANCELLABLE, deposit=deposit, can_pay_balance=can_pay_balance,
        partner_pricing=partner_pricing, payment_options=options,
    )


METHOD_SETTING = {"card": "customer_payment", "wallet": "wallet", "credit": "credit"}


async def _partner_view(uow: UnitOfWork, b: Any, can_pay: bool) -> tuple[PartnerPricingOut | None, list[PaymentOption]]:
    """Net, agency markup and commission, and how the booking may be paid: for the booking's own partner only."""
    p = uow.principal
    if b.partner_id is None or p is None or p.partner_id != b.partner_id:
        if can_pay and b.partner_id is None:
            return None, [PaymentOption(method="card", amount=b.deposit_amount or b.total_amount)]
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
    options = [PaymentOption(method=m, amount=(b.deposit_amount or b.total_amount) if m == "card" else row.net_amount)
               for m in ("wallet", "credit", "card") if METHOD_SETTING[m] in row.payment_methods] if can_pay else []
    return pricing, options


async def _corporate_view(uow: UnitOfWork, b: Any) -> CorporateTripOut:
    async with uow.system():
        r = (await uow.execute(
            """select e.id as employee_id, t.given_name || ' ' || t.family_name as employee_name, e.user_id,
                      d.name as department_name, a.id as approval_id, a.status as approval_status, a.in_policy,
                      a.violations, a.traveller_reason, a.approver_user_id, a.requested_by,
                      coalesce(ap.full_name, ap.email::text) as approver_name,
                      coalesce(dc.full_name, dc.email::text) as decided_by_name, a.decided_at, a.decision_note
               from public.corporate_employees e
               join public.travellers t on t.id = e.traveller_id
               left join public.corporate_departments d on d.id = e.department_id
               left join public.corporate_booking_approvals a on a.booking_id = :b
               left join public.user_profiles ap on ap.id = a.approver_user_id
               left join public.user_profiles dc on dc.id = a.decided_by
               where e.id = :e""", {"b": b.id, "e": b.corporate_employee_id})).one()
        allocations = [CostAllocationOut(**x._mapping) for x in await uow.execute(
            """select a.cost_centre_id, cc.code as cost_centre_code, cc.name as cost_centre_name, a.project_code,
                      a.percent, a.currency, a.amount
               from public.corporate_cost_allocations a
               join public.corporate_cost_centres cc on cc.id = a.cost_centre_id
               where a.booking_id = :b order by a.percent desc, cc.code""", {"b": b.id})]
    me = uow.principal.user_id if uow.principal else None
    pending = r.approval_status == "pending" and b.status == "pending_approval"
    own = me in (r.requested_by, r.user_id)
    can_decide = pending and not own and me is not None and (
        r.approver_user_id == me or await uow.has_permission("corporate.approve", "partner", b.partner_id))
    return CorporateTripOut(
        employee_id=r.employee_id, employee_name=r.employee_name, department_name=r.department_name,
        approval_id=r.approval_id, approval_status=r.approval_status, in_policy=r.in_policy,
        violations=list(r.violations or []), traveller_reason=r.traveller_reason, approver_name=r.approver_name,
        decided_by_name=r.decided_by_name, decided_at=r.decided_at, decision_note=r.decision_note,
        can_decide=can_decide, can_withdraw=pending and own, allocations=allocations)


async def find_booking(uow: UnitOfWork, tenant_id: UUID, reference: str, email: str) -> BookingOut:
    """A storefront booking by reference + contact email, as its customer sees it (never the commercial snapshot).

    The same "not found" answers a wrong reference, a wrong email and another storefront's booking.
    """
    async with uow.system():
        booking_id = (await uow.execute(
            """select id from public.bookings where reference = upper(:r) and contact_email = :e
                 and tenant_id = :t and sales_channel in ('b2c', 'white_label')""",
            {"r": reference, "e": email.strip(), "t": tenant_id})).scalar()
        if booking_id is None:
            raise NotFound("No booking matches that reference and email address")
        booking = await get_booking(uow, booking_id)
    return booking.model_copy(update={"commercial": None})
