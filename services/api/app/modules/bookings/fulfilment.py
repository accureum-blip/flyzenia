"""Booking fulfilment and cancellation jobs.

Each job is a state machine driven by the booking's persisted status, so it can
be retried or resumed at any point. Every external call is idempotent:
  * supplier booking  -> keyed by our booking reference
  * payment capture / void / refund -> PSP idempotency keys derived from ids
  * ledger postings   -> unique external_ref per economic event
External calls never run inside a database transaction.

Ledger model (selling currency):
  capture       Dr psp_clearing        / Cr customer_deposits        total
  ticketing     Dr customer_deposits   / Cr supplier_payable  base
                                         Cr markup_revenue    markup
                                         Cr fee_revenue       fees
  cancel before ticketing   Dr customer_deposits / Cr psp_clearing    refund (full)
  cancel after ticketing    Dr supplier_payable  / Cr psp_clearing    supplier refund

Cruises booked on a deposit (part G): the card pays the deposit, the booking is confirmed with the line and the
deposit captured; vouchers wait until the balance is paid (bookings.service.pay_balance captures it at once and
queues this job again). Cancelling before then forfeits the deposit:
  Dr customer_deposits captured / Cr psp_clearing refund, Cr supplier_payable penalty,
                                  Cr cancellation_revenue the rest of the forfeit

Partner bookings (Phase 4) add: negotiated discount (Dr negotiated_discounts), the
agency's markup owed to the partner on card bookings (Cr partner_earnings_payable),
and commission (see funds.earnings). Wallet and credit payments are held, captured,
released and refunded by funds.accounts instead of the card gateway; their deposit
is the partner's net amount, not the customer total.
"""

import json
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from app.core.crypto import decrypt_pii
from app.core.db import UnitOfWork
from app.core.jobs import TransientJobError, enqueue, job
from app.core.logging import get_logger
from app.core.money import ZERO, round_money
from app.core.runtime import runtime
from app.modules.funds import accounts as funds
from app.modules.funds import earnings
from app.modules.ledger.service import credit, debit, post
from app.modules.notifications.service import queue_email
from app.modules.partners import branding as partner_branding
from app.modules.payments.gateway import get_gateway
from app.modules.provider_routing.service import call_provider, provider_by_code
from app.modules.whitelabel import earnings as brand_earnings
from app.suppliers.base import (
    BookingPassenger,
    ExtrasProvider,
    SelectedService,
    SupplierRejected,
    SupplierUnavailable,
)

log = get_logger(__name__)
LOCK_TTL_MS = 120_000


@asynccontextmanager
async def booking_lock(booking_id: str) -> AsyncIterator[bool]:
    """Per-booking mutex across workers. Yields False if another worker holds it."""
    redis = runtime().redis
    key, token = f"lock:booking:{booking_id}", secrets.token_hex(8)
    acquired = await redis.set(key, token, nx=True, px=LOCK_TTL_MS)
    try:
        yield bool(acquired)
    finally:
        if acquired and await redis.get(key) == token:
            await redis.delete(key)


async def _load(uow: UnitOfWork, booking_id: str) -> Any:
    return (await uow.execute(
        """select b.*, b.status::text as status_text, s.base_amount, s.markup_amount, s.fees_amount, s.fx_rate,
                  s.extras_amount,
                  s.discount_amount, s.agency_markup_amount, s.commission_amount, s.reseller_markups,
                  s.applied_rules, s.promo_discount_amount
           from public.bookings b
           join public.booking_commercial_snapshots s on s.booking_id = b.id
           where b.id = :id for update of b""", {"id": booking_id})).first()


async def _live_payment(uow: UnitOfWork, booking_id: UUID) -> Any:
    return (await uow.execute(
        """select * from public.payments where booking_id = :id
           and status in ('authorised', 'captured', 'partially_refunded')
           order by status = 'authorised' desc, created_at desc""", {"id": booking_id})).first()


def awaiting_balance(b: Any) -> bool:
    return b.deposit_amount is not None and b.balance_paid_at is None


async def _transition(uow: UnitOfWork, booking_id: UUID, status: str, reason: str, **fields: Any) -> None:
    await uow.set_status_reason(reason)
    sets = ", ".join(["status = cast(:status as public.booking_status)"] + [
        f"{k} = cast(:{k} as jsonb)" if k == "supplier_meta" else f"{k} = :{k}" for k in fields])
    api_client = (await uow.execute(f"update public.bookings set {sets} where id = :id returning api_client_id",
                                    {"id": booking_id, "status": status, **fields})).scalar()
    if api_client is not None:   # the status change queued webhook deliveries (trigger)
        enqueue(uow, "webhooks.deliver")


# Hotel, car and cruise versions of the flight emails (same payload).
STAY_TEMPLATES = {"booking_confirmed": "stay_confirmed", "booking_ticketed": "stay_vouchers",
                  "booking_failed": "stay_failed"}


async def _notify(uow: UnitOfWork, b: Any, template: str, **extra: Any) -> None:
    lead = (await uow.execute(
        "select given_name, family_name from public.booking_passengers where booking_id = :id order by sequence "
        "limit 1", {"id": b.id})).first()
    item = (await uow.execute(
        """select product_type, details ->> 'name' as name,
                  case when destination is null or destination = origin then origin
                       else origin || ' to ' || destination end as location, departure_at, arrival_at,
                  (select string_agg(origin || '→' || destination, ', ' order by sequence)
                     from public.booking_items where booking_id = :id) as route
           from public.booking_items where booking_id = :id order by sequence limit 1""", {"id": b.id})).first()
    route = item.route if item else None
    if item is not None and item.product_type != "flight":
        # Hotels, cars and cruises: the place and dates instead of a route, and voucher wording.
        route = f"{item.name}, {item.location}, {item.departure_at:%d %b %Y} to {item.arrival_at:%d %b %Y}"
        template = STAY_TEMPLATES.get(template, template)
    sender: dict[str, Any] = {}
    if b.partner_id is not None:
        own = await partner_branding.effective(uow, b.partner_id)
        if own is not None:   # sent in the selling agency's name (or its distributor's)
            sender = {"brand": own.name, "_from_name": own.name, "_reply_to": own.support_email}
    await queue_email(
        uow, tenant_id=b.tenant_id, template=template, recipient=b.contact_email,
        dedupe_key=f"{template}:{b.id}",
        payload={"reference": b.reference, "name": lead.given_name if lead else "traveller", "route": route,
                 "currency": b.currency, "total": str(b.total_amount),
                 "supplier_reference": b.supplier_reference, **extra, **sender},
    )


def deposit_terms(b: Any) -> dict[str, str]:
    return {"deposit": f"{b.deposit_amount:.2f}", "balance": f"{b.total_amount - b.deposit_amount:.2f}",
            "balance_due": f"{b.balance_due_at:%d %b %Y}"}


# --------------------------------------------------------------------------- fulfil
@job("bookings.fulfil")
async def fulfil_booking(booking_id: str) -> str:
    async with booking_lock(booking_id) as acquired:
        if not acquired:
            return "locked"
        status = "pending"
        for _ in range(5):
            status = await _fulfil_step(booking_id)
            if status in ("ticketed", "supplier_failed", "done", "awaiting_balance"):
                return status
        return status


async def _fulfil_step(booking_id: str) -> str:
    rt = runtime()
    payment = None
    async with rt.db.unit_of_work(None) as uow:
        b = await _load(uow, booking_id)
        if b is None:
            return "done"
        if b.status_text in ("supplier_booking", "confirmed"):
            payment = await _live_payment(uow, b.id)
        if b.status_text == "payment_authorised":
            await _transition(uow, b.id, "supplier_booking", "sending to supplier")
            return "supplier_booking"
        if not (b.status_text == "confirmed" and b.ticketed_at is None) and b.status_text != "supplier_booking":
            return "done"
        passengers = (await uow.execute(
            "select * from public.booking_passengers where booking_id = :id order by sequence",
            {"id": b.id})).all()
        config = await provider_by_code(uow, b.provider_code)
        services = [SelectedService(id=r.supplier_service_id, kind=r.kind, quantity=r.quantity,
                                    amount=r.supplier_unit_amount, currency=r.supplier_currency.strip())
                    for r in await uow.execute(
                        """select supplier_service_id, kind, quantity, supplier_unit_amount, supplier_currency
                           from public.booking_extras where booking_id = :id order by created_at, id""",
                        {"id": b.id})]
    assert config is not None

    if b.status_text == "supplier_booking":
        pax = [BookingPassenger(passenger_type=p.passenger_type, given_name=p.given_name, family_name=p.family_name,
                                date_of_birth=p.date_of_birth, gender=p.gender,
                                document_number=decrypt_pii(p.document_number_enc),
                                document_expiry=p.document_expiry, nationality=p.nationality)
               for p in passengers]
        try:
            if services:
                # Only suppliers that listed the extras can receive them (see app.modules.search.extras).
                result = await call_provider(rt.db, rt.redis, config, "book", lambda prov: cast(
                    ExtrasProvider, prov).book(b.supplier_offer_ref, pax, b.contact_email,
                                               client_reference=b.reference, contact_phone=b.contact_phone,
                                               services=services))
            else:
                result = await call_provider(rt.db, rt.redis, config, "book", lambda prov: prov.book(
                    b.supplier_offer_ref, pax, b.contact_email, client_reference=b.reference,
                    contact_phone=b.contact_phone))
        except SupplierUnavailable as exc:
            raise TransientJobError(str(exc)) from exc
        except SupplierRejected as exc:
            await _fail_and_void(b, str(exc))
            return "supplier_failed"
        async with rt.db.unit_of_work(None) as uow:
            b = await _load(uow, booking_id)
            if b.status_text == "supplier_booking":
                await _transition(uow, b.id, "confirmed", "confirmed by supplier",
                                  supplier_reference=result.supplier_reference, confirmed_at=_now(),
                                  supplier_meta=json.dumps(result.meta))
                b = await _load(uow, booking_id)
                if awaiting_balance(b):
                    await _notify(uow, b, "deposit_confirmed", **deposit_terms(b))
                else:
                    await _notify(uow, b, "booking_confirmed")
        return "confirmed"

    # confirmed -> capture payment, then ticket
    gateway = get_gateway(rt.redis, rt.settings.payment_gateway)
    if payment is not None and payment.status == "authorised" and payment.method in funds.FUNDS_METHODS:
        async with rt.db.unit_of_work(None) as uow:
            await funds.capture(uow, payment.id)
    elif payment is not None and payment.status == "authorised":
        cap = await gateway.capture(reference=payment.gateway_reference, amount=payment.amount,
                                    currency=payment.currency, idempotency_key=f"capture:{payment.id}")
        if not cap.success:
            raise TransientJobError(f"capture failed: {cap.error_code}")
        async with rt.db.unit_of_work(None) as uow:
            await uow.execute("update public.payments set status = 'captured', captured_amount = amount "
                              "where id = :id and status = 'authorised'", {"id": payment.id})
            await uow.execute(
                "insert into public.payment_events (payment_id, kind, amount, success, gateway_reference, "
                "gateway_status) values (:p, 'capture', :a, true, :r, :s)",
                {"p": payment.id, "a": payment.amount, "r": cap.reference, "s": cap.status})
            await post(uow, tenant_id=b.tenant_id, kind="payment_capture", external_ref=f"capture:{payment.id}",
                       description=f"Card payment captured for {b.reference}", currency=b.currency,
                       booking_id=b.id, payment_id=payment.id,
                       lines=[debit("psp_clearing", payment.amount), credit("customer_deposits", payment.amount)])
    if awaiting_balance(b):
        return "awaiting_balance"    # vouchers once the balance is paid

    try:
        ticketed = await call_provider(rt.db, rt.redis, config, "ticket",
                                       lambda prov: prov.ticket(b.supplier_reference, b.supplier_meta))
    except SupplierUnavailable as exc:
        raise TransientJobError(str(exc)) from exc

    async with rt.db.unit_of_work(None) as uow:
        b = await _load(uow, booking_id)
        if b.status_text != "confirmed" or b.ticketed_at is not None:
            return "done"
        for p, number in zip(passengers, ticketed.ticket_numbers, strict=False):
            await uow.execute(
                "insert into public.booking_tickets (booking_id, passenger_id, ticket_number) values (:b, :p, :n) "
                "on conflict (ticket_number) do nothing", {"b": b.id, "p": p.id, "n": number})
        await _transition(uow, b.id, "ticketed", "tickets issued", ticketed_at=_now())
        method = payment.method if payment is not None else "card"
        by_card = method not in funds.FUNDS_METHODS
        # Card: the customer paid the total. Wallet/credit: the partner paid its net (no agency markup).
        deposited = b.total_amount if by_card else b.total_amount - b.agency_markup_amount
        # A white-label agency's own markup and service fee are owed to the agency, not platform revenue.
        brand_markup, brand_fees = await brand_earnings.agency_share(uow, b)
        lines = [debit("customer_deposits", deposited), credit("supplier_payable", b.base_amount + b.extras_amount),
                 debit("negotiated_discounts", b.discount_amount),
                 # A promo code or offer: the customer paid that much less than our price.
                 debit("promotion_discounts", b.promo_discount_amount),
                 credit("markup_revenue", b.markup_amount - brand_markup),
                 credit("fee_revenue", b.fees_amount - brand_fees),
                 credit("agency_earnings_payable", brand_markup + brand_fees, b.tenant_id)]
        if by_card and b.partner_id is not None:
            lines.append(credit("partner_earnings_payable", b.agency_markup_amount, b.partner_id))
        # Upstream partners' markups are owed to them whichever way the booking was paid.
        uplines = [(UUID(r["partner_id"]), Decimal(r["amount"])) for r in b.reseller_markups]
        lines += [credit("partner_earnings_payable", amount, upstream) for upstream, amount in uplines]
        await post(uow, tenant_id=b.tenant_id, kind="booking_fulfilment", external_ref=f"fulfil:{b.id}",
                   description=f"Booking {b.reference} ticketed", currency=b.currency, booking_id=b.id, lines=lines)
        await earnings.on_ticketed(uow, b, commission=b.commission_amount, agency_markup=b.agency_markup_amount,
                                   payment_method=method, reseller_markups=uplines)
        await brand_earnings.on_ticketed(uow, b, brand_markup, brand_fees)
        names = {p.id: f"{p.given_name} {p.family_name}" for p in passengers}
        tickets = "\n".join(f"  {names.get(p.id)}: {n}" for p, n in
                            zip(passengers, ticketed.ticket_numbers, strict=False))
        await _notify(uow, b, "booking_ticketed", tickets=tickets)
    return "ticketed"


async def _fail_and_void(b: Any, reason: str) -> None:
    rt = runtime()
    async with rt.db.unit_of_work(None) as uow:
        payment = await _live_payment(uow, b.id)
    if payment is not None and payment.status == "authorised" and payment.method not in funds.FUNDS_METHODS:
        result = await get_gateway(rt.redis, rt.settings.payment_gateway).void(
            reference=payment.gateway_reference, idempotency_key=f"void:{payment.id}")
        if not result.success:
            raise TransientJobError("void failed")
    async with rt.db.unit_of_work(None) as uow:
        current = await _load(uow, str(b.id))
        if current.status_text != "supplier_booking":
            return
        if payment is not None and payment.method in funds.FUNDS_METHODS:
            await funds.release(uow, payment.id, f"supplier rejected: {reason}")
        elif payment is not None:
            await uow.execute("update public.payments set status = 'voided' where id = :id and status = 'authorised'",
                              {"id": payment.id})
            await uow.execute("insert into public.payment_events (payment_id, kind, success, gateway_status) "
                              "values (:p, 'void', true, 'voided')", {"p": payment.id})
        await _transition(uow, b.id, "supplier_failed", f"supplier rejected: {reason}", failure_reason=reason)
        await _notify(uow, current, "booking_failed", reason=reason)


# --------------------------------------------------------------------------- cancel
@job("bookings.cancel")
async def cancel_booking(booking_id: str) -> str:
    async with booking_lock(booking_id) as acquired:
        if not acquired:
            return "locked"
        return await _cancel(booking_id)


async def _cancel(booking_id: str) -> str:
    rt = runtime()
    async with rt.db.unit_of_work(None) as uow:
        b = await _load(uow, booking_id)
        if b is None or b.status_text != "cancel_requested":
            return "done"
        payment = await _live_payment(uow, b.id)
        config = await provider_by_code(uow, b.provider_code)
    assert config is not None
    was_ticketed = b.ticketed_at is not None

    try:
        result = await call_provider(rt.db, rt.redis, config, "cancel",
                                     lambda prov: prov.cancel(b.supplier_reference, b.supplier_meta))
    except SupplierUnavailable as exc:
        raise TransientJobError(str(exc)) from exc
    except SupplierRejected as exc:
        async with rt.db.unit_of_work(None) as uow:
            await _transition(uow, b.id, "ticketed" if was_ticketed else "confirmed",
                              f"cancellation rejected by supplier: {exc}")
        return "rejected"

    if b.deposit_amount is not None and (payment is None or payment.method not in funds.FUNDS_METHODS):
        return await _cancel_paid_in_parts(booking_id, result, was_ticketed)

    captured = payment.captured_amount - payment.refunded_amount if payment else ZERO
    if was_ticketed:
        refund = min(captured, round_money(result.refund_amount * b.fx_rate, b.currency))
    else:
        refund = captured    # nothing was issued: everything goes back

    gateway = get_gateway(rt.redis, rt.settings.payment_gateway)
    refund_ref = None
    from_funds = payment is not None and payment.method in funds.FUNDS_METHODS
    if from_funds:
        pass   # wallet/credit: no external call; handled in the transaction below
    elif payment is not None and payment.status == "authorised":
        await gateway.void(reference=payment.gateway_reference, idempotency_key=f"void:{payment.id}")
    elif payment is not None and refund > ZERO:
        r = await gateway.refund(reference=payment.gateway_reference, amount=refund, currency=b.currency,
                                 idempotency_key=f"refund:{b.id}")
        if not r.success:
            raise TransientJobError(f"refund failed: {r.error_code}")
        refund_ref = r.reference

    async with rt.db.unit_of_work(None) as uow:
        b = await _load(uow, booking_id)
        if b.status_text != "cancel_requested":
            return "done"
        if from_funds and payment.status == "authorised":
            await funds.release(uow, payment.id, b.cancellation_reason or "cancelled")
        elif from_funds and refund > ZERO:
            await funds.refund(uow, payment.id, refund, was_ticketed=was_ticketed, reason=b.cancellation_reason,
                               metadata={"supplier_refund": str(result.refund_amount),
                                         "supplier_currency": result.currency,
                                         "penalty": str(result.penalty_amount)})
        elif payment is not None and payment.status == "authorised":
            await uow.execute("update public.payments set status = 'voided' where id = :id", {"id": payment.id})
        elif payment is not None and refund > ZERO:
            new_refunded = payment.refunded_amount + refund
            await uow.execute(
                """update public.payments set refunded_amount = :r,
                     status = cast(case when :r >= captured_amount then 'refunded' else 'partially_refunded' end
                                   as public.payment_status)
                   where id = :id""", {"id": payment.id, "r": new_refunded})
            await uow.execute(
                "insert into public.payment_events (payment_id, kind, amount, success, gateway_reference, "
                "gateway_status) values (:p, 'refund', :a, true, :ref, 'refunded')",
                {"p": payment.id, "a": refund, "ref": refund_ref})
            await uow.execute(
                "insert into public.refunds (payment_id, booking_id, amount, currency, status, gateway_reference, "
                "reason) values (:p, :b, :a, :c, 'succeeded', :ref, :reason)",
                {"p": payment.id, "b": b.id, "a": refund, "c": b.currency, "ref": refund_ref,
                 "reason": b.cancellation_reason})
            lines = ([debit("supplier_payable", refund)] if was_ticketed else [debit("customer_deposits", refund)])
            await post(uow, tenant_id=b.tenant_id, kind="refund", external_ref=f"cancel_refund:{b.id}",
                       description=f"Refund for cancelled booking {b.reference}", currency=b.currency,
                       booking_id=b.id, payment_id=payment.id, lines=[*lines, credit("psp_clearing", refund)],
                       metadata={"supplier_refund": str(result.refund_amount), "supplier_currency": result.currency,
                                 "penalty": str(result.penalty_amount)})
        if was_ticketed:
            share = refund / captured if captured > ZERO else Decimal(1)
            await earnings.on_cancelled(uow, b, share)
            await brand_earnings.on_cancelled(uow, b, share if refund > ZERO else ZERO)
        await uow.execute("update public.booking_tickets set status = :s where booking_id = :b",
                          {"b": b.id, "s": "refunded" if refund > ZERO else "voided"})
        await _transition(
            uow, b.id, "cancelled", "cancelled with supplier", cancelled_at=_now(),
            supplier_refund_status="received" if was_ticketed and result.refund_amount > 0 else "not_applicable",
            supplier_refund_amount=result.refund_amount if was_ticketed else None,
            customer_refund_status="refunded" if refund > ZERO else "not_applicable",
            customer_refund_amount=refund if refund > ZERO else None,
        )
        await _notify(uow, b, "booking_cancelled", refund=str(refund))
    return "cancelled"


async def _cancel_paid_in_parts(booking_id: str, result: Any, was_ticketed: bool) -> str:
    """Card bookings paid as a deposit and a balance (cruises): void what is only authorised, refund across the
    captured payments newest first. Before vouchers the customer forfeits at least the deposit when the line
    charges a penalty; after vouchers the supplier's refund is passed on, as for any booking."""
    rt = runtime()
    async with rt.db.unit_of_work(None) as uow:
        b = await _load(uow, booking_id)
        payments = (await uow.execute(
            """select * from public.payments where booking_id = :id
               and status in ('authorised', 'captured', 'partially_refunded') order by created_at desc""",
            {"id": b.id})).all()
    gateway = get_gateway(rt.redis, rt.settings.payment_gateway)
    held = [p for p in payments if p.status == "authorised"]
    paid = [p for p in payments if p.status != "authorised"]
    captured = sum((p.captured_amount - p.refunded_amount for p in paid), ZERO)
    penalty = min(captured, round_money(result.penalty_amount * b.fx_rate, b.currency))
    if was_ticketed:
        refund = min(captured, round_money(result.refund_amount * b.fx_rate, b.currency))
    else:
        forfeit = min(captured, max(penalty, b.deposit_amount if result.penalty_amount > 0 else ZERO))
        refund = captured - forfeit
    parts, left = [], refund
    for p in paid:
        amount = min(left, p.captured_amount - p.refunded_amount)
        if amount > ZERO:
            parts.append((p, amount))
            left -= amount
    for p in held:
        await gateway.void(reference=p.gateway_reference, idempotency_key=f"void:{p.id}")
    refs: dict[UUID, str | None] = {}
    for p, amount in parts:
        r = await gateway.refund(reference=p.gateway_reference, amount=amount, currency=b.currency,
                                 idempotency_key=f"refund:{b.id}:{p.id}")
        if not r.success:
            raise TransientJobError(f"refund failed: {r.error_code}")
        refs[p.id] = r.reference

    async with rt.db.unit_of_work(None) as uow:
        b = await _load(uow, booking_id)
        if b.status_text != "cancel_requested":
            return "done"
        for p in held:
            await uow.execute("update public.payments set status = 'voided' where id = :id", {"id": p.id})
            await uow.execute("insert into public.payment_events (payment_id, kind, success, gateway_status) "
                              "values (:p, 'void', true, 'voided')", {"p": p.id})
        for p, amount in parts:
            await uow.execute(
                """update public.payments set refunded_amount = refunded_amount + :a,
                     status = cast(case when refunded_amount + :a >= captured_amount then 'refunded'
                                        else 'partially_refunded' end as public.payment_status)
                   where id = :id""", {"id": p.id, "a": amount})
            await uow.execute(
                "insert into public.payment_events (payment_id, kind, amount, success, gateway_reference, "
                "gateway_status) values (:p, 'refund', :a, true, :ref, 'refunded')",
                {"p": p.id, "a": amount, "ref": refs[p.id]})
            await uow.execute(
                "insert into public.refunds (payment_id, booking_id, amount, currency, status, gateway_reference, "
                "reason) values (:p, :b, :a, :c, 'succeeded', :ref, :reason)",
                {"p": p.id, "b": b.id, "a": amount, "c": b.currency, "ref": refs[p.id],
                 "reason": b.cancellation_reason})
        meta = {"supplier_refund": str(result.refund_amount), "supplier_currency": result.currency,
                "penalty": str(result.penalty_amount)}
        if was_ticketed and refund > ZERO:
            lines = [debit("supplier_payable", refund), credit("psp_clearing", refund)]
        elif not was_ticketed and captured > ZERO:
            # The line keeps its penalty (owed to it); anything else the customer forfeits is ours.
            to_supplier = min(penalty, captured - refund)
            lines = [debit("customer_deposits", captured), credit("psp_clearing", refund),
                     credit("supplier_payable", to_supplier),
                     credit("cancellation_revenue", captured - refund - to_supplier)]
        else:
            lines = []
        if lines:
            await post(uow, tenant_id=b.tenant_id, kind="refund", external_ref=f"cancel_refund:{b.id}",
                       description=f"Cancellation of booking {b.reference}", currency=b.currency,
                       booking_id=b.id, payment_id=parts[0][0].id if parts else None, lines=lines, metadata=meta)
        if was_ticketed:
            share = refund / captured if captured > ZERO else Decimal(1)
            await earnings.on_cancelled(uow, b, share)
            await brand_earnings.on_cancelled(uow, b, share if refund > ZERO else ZERO)
        await uow.execute("update public.booking_tickets set status = :s where booking_id = :b",
                          {"b": b.id, "s": "refunded" if refund > ZERO else "voided"})
        await _transition(
            uow, b.id, "cancelled", "cancelled with supplier", cancelled_at=_now(),
            supplier_refund_status="received" if result.refund_amount > 0 else "not_applicable",
            supplier_refund_amount=result.refund_amount,
            customer_refund_status="refunded" if refund > ZERO else "not_applicable",
            customer_refund_amount=refund if refund > ZERO else None,
        )
        await _notify(uow, b, "booking_cancelled", refund=str(refund))
    return "cancelled"


# --------------------------------------------------------------------------- sweepers
@job("bookings.expire_unpaid")
async def expire_unpaid() -> int:
    async with runtime().db.unit_of_work(None) as uow:
        await uow.set_status_reason("payment window closed")
        rows = (await uow.execute(
            "update public.bookings set status = 'expired' where status in ('pending_payment', 'payment_failed') "
            "and offer_expires_at < now() returning id, api_client_id")).all()
        if any(r.api_client_id for r in rows):
            enqueue(uow, "webhooks.deliver")
    return len(rows)


@job("bookings.balance_reminders")
async def balance_reminders() -> int:
    """Daily: remind customers whose cruise balance falls due within a week (once per booking)."""
    async with runtime().db.unit_of_work(None) as uow:
        rows = (await uow.execute(
            """select * from public.bookings
               where deposit_amount is not null and balance_paid_at is null and balance_reminded_at is null
                 and status = 'confirmed' and balance_due_at < now() + interval '7 days'
               order by balance_due_at limit 500 for update skip locked""")).all()
        for b in rows:
            await _notify(uow, b, "balance_due", **deposit_terms(b))
            await uow.execute("update public.bookings set balance_reminded_at = now() where id = :id", {"id": b.id})
    return len(rows)


@job("bookings.recover")
async def recover_stuck() -> int:
    """Re-enqueue bookings whose job was lost (worker crash, broker outage)."""
    async with runtime().db.unit_of_work(None) as uow:
        rows = (await uow.execute(
            """select id, status::text as status from public.bookings
               where updated_at < now() - interval '2 minutes'
                 and (status in ('payment_authorised', 'supplier_booking', 'cancel_requested')
                      or (status = 'confirmed' and ticketed_at is null
                          and not (deposit_amount is not null and balance_paid_at is null
                                   and exists (select 1 from public.payments p where p.booking_id = bookings.id
                                               and p.status = 'captured'))))
               limit 200""")).all()
        for r in rows:
            enqueue(uow, "bookings.cancel" if r.status == "cancel_requested" else "bookings.fulfil",
                    booking_id=str(r.id))
    return len(rows)


def _now() -> datetime:
    return datetime.now(UTC)
