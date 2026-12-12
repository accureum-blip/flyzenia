"""The API sandbox: bookings made with a test key (`fz_test_…`).

Test keys search the mock supplier only. Their bookings live in `api_sandbox_bookings`, apart from real bookings:
paying one simulates the payment and ticketing at once (no wallet, credit, card, ledger or airline), and nothing is
metered or billed. Status changes raise the same webhooks as live bookings, with `"livemode": false`, so an
integration can be tested end to end. Payment token `tok_decline` simulates a declined card.
"""

import json
import secrets
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound
from app.core.jobs import enqueue
from app.modules.apidist.auth import ApiCaller
from app.modules.apidist.schemas import (
    ApiBooking,
    ApiBookingCreate,
    ApiBookingSummary,
    ApiPassengerOut,
    ApiPayment,
    ApiPaymentOut,
)
from app.modules.bookings.schemas import ItemOut
from app.modules.bookings.service import PAYMENT_WINDOW, check_passengers, check_price
from app.modules.sales.context import SalesContext
from app.modules.search.service import revalidate_offer

DECLINE_TOKEN = "tok_decline"  # noqa: S105 - a documented test value, not a secret


def _ticket() -> str:
    return "999" + "".join(secrets.choice("0123456789") for _ in range(10))


async def create(uow: UnitOfWork, ctx: SalesContext, caller: ApiCaller, body: ApiBookingCreate) -> ApiBooking:
    offer, _ = await revalidate_offer(uow, ctx, body.offer_id)
    check_price(offer, body.expected_total)
    check_passengers(offer, body.passengers)
    items = [{"sequence": seq, "origin": j.origin, "destination": j.destination,
              "departure_at": j.departure_at.isoformat(), "arrival_at": j.arrival_at.isoformat(),
              "segments": [{**s.__dict__, "departure_at": s.departure_at.isoformat(),
                            "arrival_at": s.arrival_at.isoformat()} for s in j.segments],
              "fare_brand": offer.supplier.fare.brand, "refundable": offer.supplier.fare.refundable}
             for seq, j in enumerate(offer.supplier.journeys, start=1)]
    passengers = [{"passenger_type": p.passenger_type, "given_name": p.given_name.strip(),
                   "family_name": p.family_name.strip(), "ticket_number": None} for p in body.passengers]
    deadline = min(offer.supplier.expires_at, datetime.now(UTC) + PAYMENT_WINDOW)
    async with uow.system():
        booking_id = (await uow.execute(
            """insert into public.api_sandbox_bookings
                 (api_client_id, client_reference, currency, total_amount, contact_email, items, passengers,
                  payment_deadline)
               values (:c, :ref, :cur, :total, :email, cast(:items as jsonb), cast(:px as jsonb), :deadline)
               returning id""",
            {"c": caller.client_id, "ref": (body.client_reference or "").strip() or None,
             "cur": offer.price.currency, "total": offer.price.total_amount, "email": body.contact.email,
             "items": json.dumps(items), "px": json.dumps(passengers), "deadline": deadline})).scalar_one()
    return await get(uow, caller, booking_id)


async def _locked(uow: UnitOfWork, caller: ApiCaller, booking_id: UUID) -> Any:
    row = (await uow.execute(
        "select * from public.api_sandbox_bookings where id = :id and api_client_id = :c for update",
        {"id": booking_id, "c": caller.client_id})).first()
    if row is None:
        raise NotFound("Booking not found")
    return row


async def _event(uow: UnitOfWork, row: Any, event_type: str, status: str, previous: str,
                 reason: str | None = None) -> None:
    """A webhook event for a sandbox booking, delivered like a live one (with livemode false)."""
    eid = uuid4()
    seq = (await uow.execute("select nextval('public.webhook_event_seq')")).scalar_one()
    payload = {"id": str(eid), "type": event_type, "created_at": datetime.now(UTC).isoformat(), "sequence": seq,
               "livemode": False,
               "data": {"booking_id": str(row.id), "reference": row.reference, "client_reference": row.client_reference,
                        "status": status, "previous_status": previous, "reason": reason,
                        "currency": row.currency.strip(), "total_amount": str(row.total_amount),
                        "supplier_reference": f"SBX{row.reference[4:]}" if status == "ticketed" else None}}
    await uow.execute(
        """insert into public.webhook_events
             (id, api_client_id, event_type, sandbox_booking_id, sequence, livemode, payload)
           values (:id, :c, :t, :b, :seq, false, cast(:p as jsonb))""",
        {"id": eid, "c": row.api_client_id, "t": event_type, "b": row.id, "seq": seq, "p": json.dumps(payload)})
    await uow.execute(
        """insert into public.webhook_deliveries (event_id, endpoint_id)
           select :id, e.id from public.webhook_endpoints e
           where e.api_client_id = :c and e.status = 'active' and :t = any(e.events)""",
        {"id": eid, "c": row.api_client_id, "t": event_type})
    enqueue(uow, "webhooks.deliver")


async def pay(uow: UnitOfWork, caller: ApiCaller, booking_id: UUID, body: ApiPayment) -> ApiBooking:
    async with uow.system():
        row = await _locked(uow, caller, booking_id)
        if row.status not in ("pending_payment", "payment_failed"):
            raise Conflict(f"Booking cannot be paid in status '{row.status}'")
        if row.payment_deadline <= datetime.now(UTC):
            raise Conflict("The payment window has closed; please search again", extra={"code": "booking_expired"})
        if body.method == "card" and body.payment_token == DECLINE_TOKEN:
            await uow.execute("update public.api_sandbox_bookings set status = 'payment_failed' where id = :id",
                              {"id": row.id})
            await _event(uow, row, "booking.payment_failed", "payment_failed", row.status, "card declined")
            return await get(uow, caller, booking_id)
        passengers = [{**p, "ticket_number": _ticket()} for p in row.passengers]
        await uow.execute(
            """update public.api_sandbox_bookings set status = 'ticketed', ticketed_at = now(), payment_method = :m,
                      passengers = cast(:px as jsonb) where id = :id""",
            {"id": row.id, "m": body.method, "px": json.dumps(passengers)})
        await _event(uow, row, "booking.confirmed", "confirmed", row.status)
        await _event(uow, row, "booking.ticketed", "ticketed", "confirmed")
    return await get(uow, caller, booking_id)


async def cancel(uow: UnitOfWork, caller: ApiCaller, booking_id: UUID, reason: str | None) -> ApiBooking:
    async with uow.system():
        row = await _locked(uow, caller, booking_id)
        if row.status not in ("pending_payment", "payment_failed", "ticketed"):
            raise Conflict(f"This booking is {row.status}", extra={"code": "not_cancellable"})
        why = reason or "cancelled through the API"
        await uow.execute(
            """update public.api_sandbox_bookings set status = 'cancelled', cancelled_at = now(),
                      cancellation_reason = :r where id = :id""", {"id": row.id, "r": why})
        await _event(uow, row, "booking.cancelled", "cancelled", row.status, why)
    return await get(uow, caller, booking_id)


async def get(uow: UnitOfWork, caller: ApiCaller, booking_id: UUID) -> ApiBooking:
    async with uow.system():
        r = (await uow.execute("select * from public.api_sandbox_bookings where id = :id and api_client_id = :c",
                               {"id": booking_id, "c": caller.client_id})).first()
    if r is None:
        raise NotFound("Booking not found")
    now = datetime.now(UTC)
    status = "expired" if r.status in ("pending_payment", "payment_failed") and r.payment_deadline <= now \
        else r.status
    paid = r.status == "ticketed" or (r.status == "cancelled" and r.ticketed_at is not None)
    return ApiBooking(
        id=r.id, reference=r.reference, client_reference=r.client_reference, status=status,
        currency=r.currency.strip(), total_amount=r.total_amount, contact_email=r.contact_email,
        supplier_reference=f"SBX{r.reference[4:]}" if r.ticketed_at else None, payment_deadline=r.payment_deadline,
        created_at=r.created_at, confirmed_at=r.ticketed_at, ticketed_at=r.ticketed_at, cancelled_at=r.cancelled_at,
        cancellation_reason=r.cancellation_reason, failure_reason=None,
        refund_status="succeeded" if paid and r.status == "cancelled" else "none",
        refund_amount=r.total_amount if paid and r.status == "cancelled" else None,
        can_pay=status in ("pending_payment", "payment_failed"),
        can_cancel=status in ("pending_payment", "payment_failed", "ticketed"),
        itinerary=[ItemOut(**i) for i in r.items],
        passengers=[ApiPassengerOut(**p) for p in r.passengers],
        payments=[ApiPaymentOut(method=r.payment_method, status="succeeded", currency=r.currency.strip(),
                                amount=r.total_amount)] if r.payment_method else [])


async def list_bookings(uow: UnitOfWork, caller: ApiCaller, *, client_reference: str | None, status: str | None,
                        before: datetime | None, limit: int) -> list[ApiBookingSummary]:
    async with uow.system():
        rows = (await uow.execute(
            """select id, reference, client_reference, status, currency, total_amount, created_at
               from public.api_sandbox_bookings
               where api_client_id = :c
                 and (cast(:ref as text) is null or client_reference = :ref)
                 and (cast(:st as text) is null or status = :st)
                 and (cast(:before as timestamptz) is null or created_at < :before)
               order by created_at desc limit :n""",
            {"c": caller.client_id, "ref": client_reference, "st": status, "before": before, "n": limit})).all()
    return [ApiBookingSummary(**{**r._mapping, "currency": r.currency.strip()}) for r in rows]
