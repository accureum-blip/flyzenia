"""Search and bookings through the distribution API (blueprint §4.6, §9.2).

An API client sells on the `api` channel for its partner: in the partner's currency, priced with API-channel rules
and the partner's pricing profile (and upstream reseller terms), within the partner's booking limits, and paid
with the partner's enabled payment methods (wallet, credit, or a card token). Bookings carry the client's id and
its own reference, belong to the client's house customer, and show in the partner's agent desk and reports.
A client sees only its own bookings.
"""

from datetime import datetime
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.errors import NotFound
from app.core.jobs import enqueue
from app.modules.agency.bookings import check_account_limits
from app.modules.apidist import sandbox, usage
from app.modules.apidist.auth import ApiCaller
from app.modules.apidist.schemas import (
    ApiBooking,
    ApiBookingCreate,
    ApiBookingSummary,
    ApiPassengerOut,
    ApiPayment,
    ApiPaymentOut,
)
from app.modules.bookings import queries
from app.modules.bookings.schemas import PaymentCreate
from app.modules.bookings.service import (
    Attribution,
    cancel_locked,
    check_passengers,
    check_price,
    insert_booking,
    lock_booking,
    settle_payment,
)
from app.modules.resellers.chain import load_chain
from app.modules.sales.context import SalesContext
from app.modules.search.service import revalidate_offer


async def sales_context(uow: UnitOfWork, caller: ApiCaller) -> SalesContext:
    async with uow.system():
        row = (await uow.execute(
            """select t.id as tenant_id, t.code, t.kind::text as kind, p.currency, p.partner_type::text as partner_type,
                      s.pricing_profile_id
               from public.b2b_partners p join public.tenants t on t.id = p.tenant_id
               join public.b2b_partner_settings s on s.partner_id = p.id
               where p.id = :p and t.status = 'active'""", {"p": caller.partner_id})).first()
    if row is None:
        raise NotFound("No active storefront for this API client")
    resellers, path = await load_chain(uow, caller.partner_id)
    return SalesContext(
        tenant_id=row.tenant_id, tenant_code=row.code, tenant_kind=row.kind, currency=row.currency.strip(),
        channel="api", partner_id=caller.partner_id, partner_type=row.partner_type,
        pricing_profile_id=row.pricing_profile_id, api_client_id=caller.client_id, resellers=resellers,
        reseller_path=path, sandbox=caller.sandbox)


async def create(uow: UnitOfWork, caller: ApiCaller, body: ApiBookingCreate) -> ApiBooking:
    ctx = await sales_context(uow, caller)
    if caller.sandbox:
        return await sandbox.create(uow, ctx, caller, body)
    offer, _ = await revalidate_offer(uow, ctx, body.offer_id)
    check_price(offer, body.expected_total)
    check_passengers(offer, body.passengers)
    async with uow.system():
        acct = (await uow.execute(
            """select s.max_booking_amount, s.daily_booking_limit, o.id as organisation_id,
                      (select r.parent_partner_id from public.b2b_partner_relationships r
                        where r.child_partner_id = s.partner_id and r.status = 'active') as parent_partner_id
               from public.b2b_partner_settings s
               left join public.b2b_organisations o on o.partner_id = s.partner_id
               where s.partner_id = :p""", {"p": caller.partner_id})).one()
    await check_account_limits(uow, caller.partner_id, acct.max_booking_amount, acct.daily_booking_limit,
                               offer.price.total_amount, offer.price.currency)
    booking_id = await insert_booking(uow, ctx, offer, body.passengers, body.contact, caller.customer_id, Attribution(
        partner_id=caller.partner_id, parent_partner_id=acct.parent_partner_id, organisation_id=acct.organisation_id,
        downstream_reference=(body.client_reference or "").strip() or None))
    await usage.count(caller.client_id, "bookings")
    return await get(uow, caller, booking_id)


async def _own_locked(uow: UnitOfWork, caller: ApiCaller, booking_id: UUID):
    b = await lock_booking(uow, booking_id)
    if b.api_client_id != caller.client_id:
        raise NotFound("Booking not found")
    return b


async def pay(uow: UnitOfWork, caller: ApiCaller, booking_id: UUID, body: ApiPayment) -> ApiBooking:
    if caller.sandbox:
        return await sandbox.pay(uow, caller, booking_id, body)
    b = await _own_locked(uow, caller, booking_id)
    await settle_payment(uow, b, PaymentCreate(method=body.method, payment_token=body.payment_token))
    enqueue(uow, "webhooks.deliver")   # a declined card queues booking.payment_failed
    return await get(uow, caller, booking_id)


async def cancel(uow: UnitOfWork, caller: ApiCaller, booking_id: UUID, reason: str | None) -> ApiBooking:
    if caller.sandbox:
        return await sandbox.cancel(uow, caller, booking_id, reason)
    b = await _own_locked(uow, caller, booking_id)
    await cancel_locked(uow, b, reason or "cancelled through the API")
    enqueue(uow, "webhooks.deliver")
    return await get(uow, caller, booking_id)


async def get(uow: UnitOfWork, caller: ApiCaller, booking_id: UUID) -> ApiBooking:
    if caller.sandbox:
        return await sandbox.get(uow, caller, booking_id)
    async with uow.system():
        owner = (await uow.execute("select api_client_id from public.bookings where id = :id",
                                   {"id": booking_id})).scalar()
    if owner != caller.client_id:
        raise NotFound("Booking not found")
    b = await queries.get_booking(uow, booking_id)
    return ApiBooking(
        id=b.id, reference=b.reference, client_reference=b.downstream_reference, status=b.status, currency=b.currency,
        total_amount=b.total_amount, contact_email=b.contact_email, supplier_reference=b.supplier_reference,
        payment_deadline=b.offer_expires_at, created_at=b.created_at, confirmed_at=b.confirmed_at,
        ticketed_at=b.ticketed_at, cancelled_at=b.cancelled_at, cancellation_reason=b.cancellation_reason,
        failure_reason=b.failure_reason, refund_status=b.customer_refund_status,
        refund_amount=b.customer_refund_amount, can_pay=b.can_pay, can_cancel=b.can_cancel, itinerary=b.items,
        passengers=[ApiPassengerOut(passenger_type=p.passenger_type, given_name=p.given_name,
                                    family_name=p.family_name, ticket_number=p.ticket_number) for p in b.passengers],
        payments=[ApiPaymentOut(method=p.method, status=p.status, currency=p.currency, amount=p.amount)
                  for p in b.payments])


async def list_bookings(uow: UnitOfWork, caller: ApiCaller, *, client_reference: str | None, status: str | None,
                        before: datetime | None, limit: int) -> list[ApiBookingSummary]:
    if caller.sandbox:
        return await sandbox.list_bookings(uow, caller, client_reference=client_reference, status=status,
                                           before=before, limit=limit)
    async with uow.system():
        rows = (await uow.execute(
            """select id, reference, downstream_reference as client_reference, status::text as status, currency,
                      total_amount, created_at
               from public.bookings
               where api_client_id = :c
                 and (cast(:ref as text) is null or downstream_reference = :ref)
                 and (cast(:st as text) is null or status::text = :st)
                 and (cast(:before as timestamptz) is null or created_at < :before)
               order by created_at desc limit :n""",
            {"c": caller.client_id, "ref": client_reference, "st": status, "before": before, "n": limit})).all()
    return [ApiBookingSummary(**{**r._mapping, "currency": r.currency.strip()}) for r in rows]
