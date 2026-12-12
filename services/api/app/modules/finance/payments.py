"""Refunds and chargebacks (blueprint P6).

Refunds are created by cancellations (card refunds through the gateway, wallet/credit refunds to funds); this
module only reports them. Disputes are chargebacks the payment provider notifies us of: finance records them
against a card payment and resolves them. A lost dispute means the provider took the money back:
    Dr chargeback_losses / Cr psp_clearing
"""

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.money import ZERO
from app.modules.finance.schemas import DisputeIn, DisputeOut, DisputeResolve, RefundOut
from app.modules.ledger.service import credit, debit, post
from app.modules.notifications.service import queue_email


async def refunds(uow: UnitOfWork, *, status: str | None, method: str | None, date_from: date | None,
                  date_to: date | None, limit: int) -> list[RefundOut]:
    async with uow.system():
        rows = await uow.execute(
            """
            select r.id, r.booking_id, b.reference as booking_reference, b.sales_channel::text as channel,
                   coalesce(p.trading_name, p.legal_name) as partner_name, pm.method::text as method, r.status,
                   r.currency, r.amount, r.reason, r.gateway_reference, r.created_at
            from public.refunds r
            join public.bookings b on b.id = r.booking_id
            join public.payments pm on pm.id = r.payment_id
            left join public.b2b_partners p on p.id = b.partner_id
            where (cast(:s as text) is null or r.status = :s)
              and (cast(:m as text) is null or pm.method::text = :m)
              and (cast(:f as date) is null or r.created_at >= cast(:f as date))
              and (cast(:t as date) is null or r.created_at < cast(:t as date) + 1)
            order by r.created_at desc limit :n
            """, {"s": status, "m": method, "f": date_from, "t": date_to, "n": limit})
        return [RefundOut(**r._mapping) for r in rows]


DISPUTE_SQL = """
    select d.id, d.payment_id, d.booking_id, b.reference as booking_reference,
           coalesce(p.trading_name, p.legal_name) as partner_name, d.currency, d.amount, d.reason_code,
           d.provider_reference, d.status, d.note, d.opened_at, coalesce(o.full_name, o.email::text) as opened_by_name,
           d.resolved_at, coalesce(rv.full_name, rv.email::text) as resolved_by_name, d.resolution_note,
           d.source, d.recovered_at, b.partner_id,
           (d.status = 'lost' and d.recovered_at is null and b.partner_id is not null) as recoverable
    from public.payment_disputes d
    join public.bookings b on b.id = d.booking_id
    left join public.b2b_partners p on p.id = b.partner_id
    left join public.user_profiles o on o.id = d.opened_by
    left join public.user_profiles rv on rv.id = d.resolved_by
"""


async def disputes(uow: UnitOfWork, status: str | None) -> list[DisputeOut]:
    async with uow.system():
        rows = await uow.execute(DISPUTE_SQL + " where cast(:s as text) is null or d.status = :s "
                                 "order by (d.status = 'open') desc, d.opened_at desc limit 500", {"s": status})
        return [DisputeOut(**r._mapping) for r in rows]


async def _dispute(uow: UnitOfWork, dispute_id: UUID) -> DisputeOut:
    row = (await uow.execute(DISPUTE_SQL + " where d.id = :id", {"id": dispute_id})).first()
    if row is None:
        raise NotFound("Dispute not found")
    return DisputeOut(**row._mapping)


async def open_dispute(uow: UnitOfWork, body: DisputeIn) -> DisputeOut:
    assert uow.principal is not None
    async with uow.system():
        pay = (await uow.execute(
            """select pm.id, pm.booking_id, pm.tenant_id, pm.currency, pm.captured_amount, pm.refunded_amount
               from public.payments pm join public.bookings b on b.id = pm.booking_id
               where b.reference = :ref and pm.method = 'card' and pm.captured_amount > 0
               order by pm.created_at desc limit 1 for update of pm""",
            {"ref": body.booking_reference.strip().upper()})).first()
        if pay is None:
            raise NotFound("No captured card payment for that booking", extra={"code": "no_card_payment"})
        return await record_dispute(uow, pay, amount=body.amount, reason_code=body.reason_code,
                                    provider_reference=body.provider_reference, note=body.note,
                                    opened_by=uow.principal.user_id, source="manual")


async def record_dispute(uow: UnitOfWork, pay: Any, *, amount: Decimal, reason_code: str,
                         provider_reference: str | None, note: str | None, opened_by: UUID | None,
                         source: str) -> DisputeOut:
    """Open a dispute on a locked captured card payment (staff entry or the provider's webhook). Runs as backend."""
    disputed: Decimal = (await uow.execute(
        "select coalesce(sum(amount), 0) from public.payment_disputes where payment_id = :p and status <> 'won'",
        {"p": pay.id})).scalar_one()
    room = pay.captured_amount - pay.refunded_amount - disputed
    if amount > room:
        raise Unprocessable(f"At most {max(room, ZERO):.2f} {pay.currency} of this payment can be disputed",
                            extra={"code": "amount_too_high"})
    if (await uow.execute("select 1 from public.payment_disputes where payment_id = :p and status = 'open'",
                          {"p": pay.id})).first():
        raise Conflict("This payment already has an open dispute", extra={"code": "dispute_open"})
    dispute_id: UUID = (await uow.execute(
        """insert into public.payment_disputes (tenant_id, payment_id, booking_id, amount, currency, reason_code,
                                                provider_reference, note, opened_by, source)
           values (:t, :p, :b, :a, :c, :rc, :pr, :n, :by, :src) returning id""",
        {"t": pay.tenant_id, "p": pay.id, "b": pay.booking_id, "a": amount, "c": pay.currency,
         "rc": reason_code.strip(), "pr": provider_reference, "n": note, "by": opened_by, "src": source})).scalar_one()
    out = await _dispute(uow, dispute_id)
    await audit.record(uow, action="dispute.opened", resource_type="booking", resource_id=pay.booking_id,
                       tenant_id=pay.tenant_id, after=out.model_dump(mode="json"),
                       actor_type=None if opened_by else "system")
    return out


async def resolve_dispute(uow: UnitOfWork, dispute_id: UUID, body: DisputeResolve) -> DisputeOut:
    assert uow.principal is not None
    out = await close_dispute(uow, dispute_id, body.outcome, body.note, resolved_by=uow.principal.user_id)
    if body.outcome == "lost" and body.recover_from_partner:
        out = await recover_from_partner(uow, dispute_id)
    return out


async def close_dispute(uow: UnitOfWork, dispute_id: UUID, outcome: str, note: str | None,
                        resolved_by: UUID | None) -> DisputeOut:
    """Won: nothing is posted. Lost: the provider kept the money (Dr chargeback_losses / Cr psp_clearing)."""
    async with uow.system():
        d = (await uow.execute("select * from public.payment_disputes where id = :id for update",
                               {"id": dispute_id})).first()
        if d is None:
            raise NotFound("Dispute not found")
        if d.status != "open":
            raise Conflict(f"This dispute is already {d.status}", extra={"code": "dispute_closed"})
        txn = None
        if outcome == "lost":
            reference = (await uow.execute("select reference from public.bookings where id = :b",
                                           {"b": d.booking_id})).scalar_one()
            txn = await post(uow, tenant_id=d.tenant_id, kind="chargeback", external_ref=f"chargeback:{d.id}",
                             description=f"Chargeback lost on {reference} ({d.reason_code})", currency=d.currency,
                             booking_id=d.booking_id, payment_id=d.payment_id,
                             lines=[debit("chargeback_losses", d.amount), credit("psp_clearing", d.amount)])
        await uow.execute(
            """update public.payment_disputes set status = :s, resolved_at = now(), resolved_by = :by,
                      resolution_note = :n, ledger_transaction_id = :txn where id = :id""",
            {"s": outcome, "by": resolved_by, "n": note, "txn": txn, "id": dispute_id})
        out = await _dispute(uow, dispute_id)
    await audit.record(uow, action=f"dispute.{outcome}", resource_type="booking", resource_id=d.booking_id,
                       tenant_id=d.tenant_id, after=out.model_dump(mode="json"),
                       actor_type=None if resolved_by else "system")
    return out


async def recover_from_partner(uow: UnitOfWork, dispute_id: UUID) -> DisputeOut:
    """Charge a lost chargeback to the partner whose customer paid by card: debited from the partner's wallet
    (Dr partner_wallet / Cr chargeback_losses). Refused if the wallet does not have the amount available."""
    from app.modules.funds import accounts

    assert uow.principal is not None
    async with uow.system():
        d = (await uow.execute(
            """select d.*, b.partner_id, b.reference from public.payment_disputes d
               join public.bookings b on b.id = d.booking_id where d.id = :id for update of d""",
            {"id": dispute_id})).first()
        if d is None:
            raise NotFound("Dispute not found")
        if d.status != "lost":
            raise Conflict("Only a lost chargeback can be recovered", extra={"code": "not_lost"})
        if d.recovered_at is not None:
            raise Conflict("This chargeback was already recovered", extra={"code": "already_recovered"})
        if d.partner_id is None:
            raise Unprocessable("This booking was not sold by a partner", extra={"code": "no_partner"})
        fid = await accounts.recover_chargeback(uow, d.partner_id, d.amount, currency=d.currency.strip(),
                                                dispute_id=dispute_id, booking_reference=d.reference)
        await uow.execute(
            """update public.payment_disputes set recovered_at = now(), recovered_by = :by,
                      recovery_funds_transaction_id = :f where id = :id""",
            {"by": uow.principal.user_id, "f": fid, "id": dispute_id})
        contact = (await uow.execute("select contact_email::text from public.b2b_partner_profiles "
                                     "where partner_id = :p", {"p": d.partner_id})).scalar_one_or_none()
        out = await _dispute(uow, dispute_id)
    if contact:
        await queue_email(uow, tenant_id=d.tenant_id, template="chargeback_recovered", recipient=contact, payload={
            "reference": d.reference, "amount": f"{d.amount:.2f}", "currency": d.currency.strip(),
            "reason_code": d.reason_code}, dedupe_key=f"chargeback-recovered:{dispute_id}")
    await audit.record(uow, action="dispute.recovered", resource_type="booking", resource_id=d.booking_id,
                       tenant_id=d.tenant_id, metadata={"partner_id": str(d.partner_id), "amount": str(d.amount)})
    return out
