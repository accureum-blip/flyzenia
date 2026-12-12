"""Partner funds: wallet and credit account (blueprint §10).

Every movement is one balanced ledger posting plus an update of the balance
projection (b2b_wallets / b2b_credit_accounts) and an append-only
b2b_funds_transactions row, all in the caller's database transaction with the
projection row locked. finance.reconcile checks projections against the ledger.

Ledger (selling currency, accounts marked * are owned by the partner):
  top-up           Dr psp_clearing            / Cr partner_wallet*
  wallet hold      Dr partner_wallet*         / Cr partner_wallet_held*
  wallet capture   Dr partner_wallet_held*    / Cr customer_deposits
  wallet release   Dr partner_wallet_held*    / Cr partner_wallet*
  credit hold      Dr partner_credit_held*    / Cr credit_commitments          (memo pair)
  credit capture   Dr credit_commitments      / Cr partner_credit_held*
                   Dr partner_receivable*     / Cr customer_deposits
  credit release   Dr credit_commitments      / Cr partner_credit_held*
  refund           Dr supplier_payable (ticketed) or customer_deposits
                                              / Cr partner_receivable* (up to what is owed), rest Cr partner_wallet*
  adjustment +/-   Dr funds_adjustments       / Cr partner_wallet*   (or the reverse)
  settlement       Dr bank_clearing           / Cr partner_receivable*
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.money import ZERO
from app.core.runtime import runtime
from app.modules.ledger.service import Line, credit, debit, post
from app.modules.payments.gateway import get_gateway

WALLET, CREDIT = "wallet", "credit"
FUNDS_METHODS = (WALLET, CREDIT)
GATEWAY_NAME = "partner_funds"


@dataclass(frozen=True)
class PartnerRef:
    partner_id: UUID
    tenant_id: UUID
    currency: str


async def partner_ref(uow: UnitOfWork, partner_id: UUID) -> PartnerRef:
    async with uow.system():
        row = (await uow.execute("select id, tenant_id, currency from public.b2b_partners where id = :p",
                                 {"p": partner_id})).first()
    if row is None:
        raise NotFound("Partner not found")
    return PartnerRef(row.id, row.tenant_id, row.currency.strip())


async def lock_wallet(uow: UnitOfWork, ref: PartnerRef) -> Any:
    """The partner's wallet row, created on first use, locked for this transaction."""
    async with uow.system():
        await uow.execute(
            "insert into public.b2b_wallets (partner_id, tenant_id, currency) values (:p, :t, :c) "
            "on conflict (partner_id) do nothing", {"p": ref.partner_id, "t": ref.tenant_id, "c": ref.currency})
        return (await uow.execute("select * from public.b2b_wallets where partner_id = :p for update",
                                  {"p": ref.partner_id})).first()


async def lock_credit(uow: UnitOfWork, partner_id: UUID) -> Any:
    async with uow.system():
        return (await uow.execute("select * from public.b2b_credit_accounts where partner_id = :p for update",
                                  {"p": partner_id})).first()


async def _log(uow: UnitOfWork, ref: PartnerRef, account: str, kind: str, amount: Decimal, *,
               ledger_txn: UUID | None, booking_id: UUID | None = None, payment_id: UUID | None = None,
               reference: str | None = None, note: str | None = None) -> UUID:
    """Append the movement, with the projection as it stands after it."""
    table = "b2b_wallets" if account == WALLET else "b2b_credit_accounts"
    figure = "balance" if account == WALLET else "used"
    async with uow.system():
        return (await uow.execute(
            f"""insert into public.b2b_funds_transactions
                  (partner_id, tenant_id, account, kind, amount, currency, balance_after, held_after, booking_id,
                   payment_id, ledger_transaction_id, reference, note, created_by)
                select :p, :t, :acc, cast(:kind as public.b2b_funds_kind), :amt, :cur, x.{figure}, x.held, :b,
                       :pay, :txn, :ref, :note, :by
                from public.{table} x where x.partner_id = :p
                returning id""",
            {"p": ref.partner_id, "t": ref.tenant_id, "acc": account, "kind": kind, "amt": amount,
             "cur": ref.currency, "b": booking_id, "pay": payment_id, "txn": ledger_txn, "ref": reference,
             "note": note, "by": uow.principal.user_id if uow.principal else None})).scalar_one()


async def _post(uow: UnitOfWork, ref: PartnerRef, kind: str, external_ref: str, description: str,
                lines: list[Line], *, booking_id: UUID | None = None, payment_id: UUID | None = None,
                metadata: dict[str, Any] | None = None) -> UUID:
    txn = await post(uow, tenant_id=ref.tenant_id, kind=kind, external_ref=external_ref, description=description,
                     currency=ref.currency, lines=lines, booking_id=booking_id, payment_id=payment_id,
                     metadata=metadata)
    if txn is None:   # callers check state under lock first, so a repeat means a logic error
        raise Conflict(f"ledger event {external_ref} was already posted")
    return txn


# ---------------------------------------------------------------- booking payments --
async def hold(uow: UnitOfWork, *, booking: Any, method: str, amount: Decimal) -> UUID:
    """Reserve partner funds for a booking before the supplier is called. Returns the payment id."""
    ref = await partner_ref(uow, booking.partner_id)
    if booking.currency.strip() != ref.currency:
        raise Conflict("The booking is not in your account currency", extra={"code": "currency_mismatch"})
    pid = booking.partner_id
    async with uow.system():
        if method == WALLET:
            w = await lock_wallet(uow, ref)
            if w.balance - w.held < amount:
                raise Conflict("There are not enough funds in your wallet for this booking",
                               extra={"code": "insufficient_funds"})
            lines = [debit("partner_wallet", amount, pid), credit("partner_wallet_held", amount, pid)]
        else:
            c = await lock_credit(uow, pid)
            if c is None or c.credit_limit <= ZERO:
                raise Conflict("Your account has no credit facility", extra={"code": "credit_unavailable"})
            if c.status != "active":
                raise Conflict("Your credit account is on hold; contact us", extra={"code": "credit_frozen"})
            if c.overdue_grace_days is not None:
                from app.modules.finance.invoicing import oldest_overdue_days  # finance builds on funds

                overdue = await oldest_overdue_days(uow, pid)
                if overdue > c.overdue_grace_days:
                    raise Conflict(f"Booking on credit is paused: an invoice is {overdue} days overdue. "
                                   "Pay it, or use another payment method",
                                   extra={"code": "credit_overdue", "days_overdue": overdue})
            if c.credit_limit - c.used - c.held < amount:
                raise Conflict("This booking would exceed your credit limit", extra={"code": "credit_limit_exceeded"})
            lines = [debit("partner_credit_held", amount, pid), credit("credit_commitments", amount)]

        payment_id = (await uow.execute(
            """insert into public.payments (booking_id, tenant_id, method, gateway, status, currency, amount)
               values (:b, :t, cast(:m as public.payment_source), :gw, 'authorised', :cur, :amt) returning id""",
            {"b": booking.id, "t": booking.tenant_id, "m": method, "gw": GATEWAY_NAME, "cur": ref.currency,
             "amt": amount})).scalar_one()
        await uow.execute(
            "insert into public.payment_events (payment_id, kind, amount, success, gateway_status) "
            "values (:p, 'authorise', :a, true, 'held')", {"p": payment_id, "a": amount})
        txn = await _post(uow, ref, "funds_hold", f"hold:{payment_id}",
                          f"{method.title()} hold for booking {booking.reference}", lines,
                          booking_id=booking.id, payment_id=payment_id)
        table = "b2b_wallets" if method == WALLET else "b2b_credit_accounts"
        await uow.execute(f"update public.{table} set held = held + :a where partner_id = :p",
                          {"a": amount, "p": pid})
        await _log(uow, ref, method, "hold", amount, ledger_txn=txn, booking_id=booking.id, payment_id=payment_id,
                   reference=booking.reference)
    return payment_id


async def _lock_payment(uow: UnitOfWork, payment_id: UUID) -> Any:
    return (await uow.execute(
        """select p.*, p.method::text as method_text, b.partner_id, b.reference
           from public.payments p join public.bookings b on b.id = p.booking_id
           where p.id = :id for update of p""", {"id": payment_id})).first()


async def capture(uow: UnitOfWork, payment_id: UUID) -> bool:
    """Take held funds when the supplier has confirmed. False if already done."""
    async with uow.system():
        p = await _lock_payment(uow, payment_id)
        if p is None or p.status != "authorised" or p.method_text not in FUNDS_METHODS:
            return False
        ref = await partner_ref(uow, p.partner_id)
        amt, pid = p.amount, p.partner_id
        if p.method_text == WALLET:
            await lock_wallet(uow, ref)
            lines = [debit("partner_wallet_held", amt, pid), credit("customer_deposits", amt)]
            await uow.execute("update public.b2b_wallets set held = held - :a, balance = balance - :a "
                              "where partner_id = :p", {"a": amt, "p": pid})
        else:
            await lock_credit(uow, pid)
            lines = [debit("credit_commitments", amt), credit("partner_credit_held", amt, pid),
                     debit("partner_receivable", amt, pid), credit("customer_deposits", amt)]
            await uow.execute("update public.b2b_credit_accounts set held = held - :a, used = used + :a "
                              "where partner_id = :p", {"a": amt, "p": pid})
        txn = await _post(uow, ref, "payment_capture", f"capture:{p.id}",
                          f"{p.method_text.title()} payment taken for {p.reference}", lines,
                          booking_id=p.booking_id, payment_id=p.id)
        await uow.execute("update public.payments set status = 'captured', captured_amount = amount where id = :id",
                          {"id": p.id})
        await uow.execute("insert into public.payment_events (payment_id, kind, amount, success, gateway_status) "
                          "values (:p, 'capture', :a, true, 'captured')", {"p": p.id, "a": amt})
        await _log(uow, ref, p.method_text, "capture", amt, ledger_txn=txn, booking_id=p.booking_id,
                   payment_id=p.id, reference=p.reference)
    return True


async def release(uow: UnitOfWork, payment_id: UUID, reason: str) -> bool:
    """Give back a hold (supplier failure, cancellation before confirmation)."""
    async with uow.system():
        p = await _lock_payment(uow, payment_id)
        if p is None or p.status != "authorised" or p.method_text not in FUNDS_METHODS:
            return False
        ref = await partner_ref(uow, p.partner_id)
        amt, pid = p.amount, p.partner_id
        if p.method_text == WALLET:
            await lock_wallet(uow, ref)
            lines = [debit("partner_wallet_held", amt, pid), credit("partner_wallet", amt, pid)]
            await uow.execute("update public.b2b_wallets set held = held - :a where partner_id = :p",
                              {"a": amt, "p": pid})
        else:
            await lock_credit(uow, pid)
            lines = [debit("credit_commitments", amt), credit("partner_credit_held", amt, pid)]
            await uow.execute("update public.b2b_credit_accounts set held = held - :a where partner_id = :p",
                              {"a": amt, "p": pid})
        txn = await _post(uow, ref, "funds_release", f"release:{p.id}",
                          f"{p.method_text.title()} hold released for {p.reference}", lines,
                          booking_id=p.booking_id, payment_id=p.id, metadata={"reason": reason})
        await uow.execute("update public.payments set status = 'voided' where id = :id", {"id": p.id})
        await uow.execute("insert into public.payment_events (payment_id, kind, success, gateway_status) "
                          "values (:p, 'void', true, 'released')", {"p": p.id})
        await _log(uow, ref, p.method_text, "release", amt, ledger_txn=txn, booking_id=p.booking_id,
                   payment_id=p.id, reference=p.reference, note=reason)
    return True


async def refund(uow: UnitOfWork, payment_id: UUID, amount: Decimal, *, was_ticketed: bool,
                 reason: str | None, metadata: dict[str, Any] | None = None) -> bool:
    """Return money for a cancelled booking: credit used is reduced first, anything over goes to the wallet."""
    async with uow.system():
        p = await _lock_payment(uow, payment_id)
        if (p is None or p.method_text not in FUNDS_METHODS or p.status not in ("captured", "partially_refunded")
                or amount <= ZERO or amount > p.captured_amount - p.refunded_amount):
            return False
        ref = await partner_ref(uow, p.partner_id)
        pid = p.partner_id
        source = "supplier_payable" if was_ticketed else "customer_deposits"
        to_wallet = amount
        lines = [debit(source, amount)]
        if p.method_text == CREDIT:
            c = await lock_credit(uow, pid)
            to_credit = min(amount, c.used)
            to_wallet = amount - to_credit
            if to_credit > ZERO:
                lines.append(credit("partner_receivable", to_credit, pid))
                await uow.execute("update public.b2b_credit_accounts set used = used - :a where partner_id = :p",
                                  {"a": to_credit, "p": pid})
        if to_wallet > ZERO:
            await lock_wallet(uow, ref)
            lines.append(credit("partner_wallet", to_wallet, pid))
            await uow.execute("update public.b2b_wallets set balance = balance + :a where partner_id = :p",
                              {"a": to_wallet, "p": pid})
        txn = await _post(uow, ref, "refund", f"cancel_refund:{p.booking_id}",
                          f"Refund for cancelled booking {p.reference}", lines, booking_id=p.booking_id,
                          payment_id=p.id, metadata=metadata)
        refunded = p.refunded_amount + amount
        await uow.execute(
            """update public.payments set refunded_amount = :r,
                 status = cast(case when :r >= captured_amount then 'refunded' else 'partially_refunded' end
                               as public.payment_status)
               where id = :id""", {"id": p.id, "r": refunded})
        await uow.execute("insert into public.payment_events (payment_id, kind, amount, success, gateway_status) "
                          "values (:p, 'refund', :a, true, 'refunded')", {"p": p.id, "a": amount})
        await uow.execute(
            "insert into public.refunds (payment_id, booking_id, amount, currency, status, reason) "
            "values (:p, :b, :a, :c, 'succeeded', :r)",
            {"p": p.id, "b": p.booking_id, "a": amount, "c": ref.currency, "r": reason})
        if p.method_text == CREDIT and amount - to_wallet > ZERO:
            await _log(uow, ref, CREDIT, "refund", amount - to_wallet, ledger_txn=txn, booking_id=p.booking_id,
                       payment_id=p.id, reference=p.reference)
        if to_wallet > ZERO:
            await _log(uow, ref, WALLET, "refund", to_wallet, ledger_txn=txn, booking_id=p.booking_id,
                       payment_id=p.id, reference=p.reference)
    return True


# ------------------------------------------------------------------- wallet and credit --
async def top_up(uow: UnitOfWork, partner_id: UUID, amount: Decimal, token: str, key: str) -> UUID:
    """Card top-up: authorise and capture with the PSP, then credit the wallet."""
    ref = await partner_ref(uow, partner_id)
    rt = runtime()
    gateway = get_gateway(rt.redis, rt.settings.payment_gateway)
    auth = await gateway.authorise(amount=amount, currency=ref.currency, token=token,
                                   idempotency_key=f"topup-auth:{key}", description="Wallet top-up")
    if not auth.success or auth.reference is None:
        raise Unprocessable(auth.error_message or "The card was declined",
                            extra={"code": "payment_declined", "decline_code": auth.error_code})
    cap = await gateway.capture(reference=auth.reference, amount=amount, currency=ref.currency,
                                idempotency_key=f"topup-capture:{key}")
    if not cap.success:
        raise Unprocessable("The card payment could not be completed", extra={"code": "payment_declined"})
    async with uow.system():
        await lock_wallet(uow, ref)
        txn = await _post(uow, ref, "wallet_top_up", f"topup:{auth.reference}", "Wallet top-up by card",
                          [debit("psp_clearing", amount), credit("partner_wallet", amount, partner_id)])
        await uow.execute("update public.b2b_wallets set balance = balance + :a where partner_id = :p",
                          {"a": amount, "p": partner_id})
        fid = await _log(uow, ref, WALLET, "top_up", amount, ledger_txn=txn, reference=auth.reference)
    await audit.record(uow, action="wallet.top_up", resource_type="partner", resource_id=partner_id,
                       tenant_id=ref.tenant_id, metadata={"amount": str(amount), "currency": ref.currency,
                                                          "gateway_reference": auth.reference})
    return fid


async def bank_top_up(uow: UnitOfWork, partner_id: UUID, amount: Decimal, *, transfer_id: UUID, reference: str,
                      note: str | None) -> UUID:
    """Finance saw a bank transfer arrive: credit the wallet (bank_clearing -> partner_wallet), once per transfer."""
    ref = await partner_ref(uow, partner_id)
    async with uow.system():
        await lock_wallet(uow, ref)
        txn = await _post(uow, ref, "wallet_top_up", f"bank-topup:{transfer_id}",
                          f"Wallet top-up by bank transfer {reference}",
                          [debit("bank_clearing", amount), credit("partner_wallet", amount, partner_id)],
                          metadata={"reference": reference, "transfer_id": str(transfer_id)})
        await uow.execute("update public.b2b_wallets set balance = balance + :a where partner_id = :p",
                          {"a": amount, "p": partner_id})
        return await _log(uow, ref, WALLET, "top_up", amount, ledger_txn=txn, reference=reference, note=note)


async def adjust(uow: UnitOfWork, partner_id: UUID, amount: Decimal, reason: str) -> UUID:
    """Finance correction to a wallet: positive credits the partner, negative debits available funds."""
    ref = await partner_ref(uow, partner_id)
    async with uow.system():
        w = await lock_wallet(uow, ref)
        if amount < ZERO and w.balance - w.held < -amount:
            raise Conflict("The wallet does not have that much available", extra={"code": "insufficient_funds"})
        magnitude = abs(amount)
        lines = ([debit("funds_adjustments", magnitude), credit("partner_wallet", magnitude, partner_id)]
                 if amount > ZERO else
                 [debit("partner_wallet", magnitude, partner_id), credit("funds_adjustments", magnitude)])
        txn = await _post(uow, ref, "adjustment", f"adjust:{uuid4()}", f"Wallet adjustment: {reason}", lines,
                          metadata={"reason": reason})
        await uow.execute("update public.b2b_wallets set balance = balance + :a where partner_id = :p",
                          {"a": amount, "p": partner_id})
        fid = await _log(uow, ref, WALLET, "adjustment", amount, ledger_txn=txn, note=reason)
    await audit.record(uow, action="wallet.adjusted", resource_type="partner", resource_id=partner_id,
                       tenant_id=ref.tenant_id, metadata={"amount": str(amount), "reason": reason})
    return fid


async def settle(uow: UnitOfWork, partner_id: UUID, amount: Decimal, reference: str, note: str | None) -> UUID:
    """The partner paid (part of) what it owes on credit."""
    ref = await partner_ref(uow, partner_id)
    async with uow.system():
        c = await lock_credit(uow, partner_id)
        if c is None:
            raise NotFound("This partner has no credit account")
        if amount > c.used:
            raise Unprocessable(f"Only {c.used} {ref.currency} is outstanding", extra={"code": "overpayment"})
        txn = await _post(uow, ref, "credit_settlement", f"settle:{uuid4()}", f"Credit settlement {reference}",
                          [debit("bank_clearing", amount), credit("partner_receivable", amount, partner_id)],
                          metadata={"reference": reference})
        await uow.execute("update public.b2b_credit_accounts set used = used - :a where partner_id = :p",
                          {"a": amount, "p": partner_id})
        fid = await _log(uow, ref, CREDIT, "settlement", amount, ledger_txn=txn, reference=reference, note=note)
    await audit.record(uow, action="credit.settled", resource_type="partner", resource_id=partner_id,
                       tenant_id=ref.tenant_id, metadata={"amount": str(amount), "reference": reference})
    return fid


async def recover_chargeback(uow: UnitOfWork, partner_id: UUID, amount: Decimal, *, currency: str, dispute_id: UUID,
                             booking_reference: str) -> UUID:
    """A lost card chargeback charged to the selling partner: Dr partner_wallet / Cr chargeback_losses."""
    ref = await partner_ref(uow, partner_id)
    if currency != ref.currency:
        raise Unprocessable(f"The chargeback is in {currency}; the partner's wallet is in {ref.currency}",
                            extra={"code": "currency_mismatch"})
    async with uow.system():
        w = await lock_wallet(uow, ref)
        if w.balance - w.held < amount:
            raise Conflict(f"The partner's wallet has only {w.balance - w.held:.2f} {ref.currency} available",
                           extra={"code": "insufficient_funds"})
        reason = f"Chargeback recovered on {booking_reference}"
        txn = await _post(uow, ref, "chargeback_recovery", f"chargeback-recovery:{dispute_id}", reason,
                          [debit("partner_wallet", amount, partner_id), credit("chargeback_losses", amount)],
                          metadata={"dispute_id": str(dispute_id)})
        await uow.execute("update public.b2b_wallets set balance = balance - :a where partner_id = :p",
                          {"a": amount, "p": partner_id})
        return await _log(uow, ref, WALLET, "adjustment", -amount, ledger_txn=txn, note=reason)


async def credit_note(uow: UnitOfWork, partner_id: UUID, amount: Decimal, *, number: str, reason: str) -> UUID:
    """A credit note against an invoice: the partner owes less (Dr credit_notes_issued / Cr partner_receivable)."""
    ref = await partner_ref(uow, partner_id)
    async with uow.system():
        c = await lock_credit(uow, partner_id)
        if c is None:
            raise NotFound("This partner has no credit account")
        if amount > c.used:
            raise Unprocessable(f"Only {c.used} {ref.currency} is owed on credit", extra={"code": "overcredit"})
        txn = await _post(uow, ref, "credit_note", f"credit-note:{number}", f"Credit note {number}: {reason}",
                          [debit("credit_notes_issued", amount), credit("partner_receivable", amount, partner_id)],
                          metadata={"credit_note": number})
        await uow.execute("update public.b2b_credit_accounts set used = used - :a where partner_id = :p",
                          {"a": amount, "p": partner_id})
        return await _log(uow, ref, CREDIT, "credit_note", amount, ledger_txn=txn, reference=number, note=reason)


async def set_credit(uow: UnitOfWork, partner_id: UUID, *, credit_limit: Decimal, status: str,
                     payment_terms_days: int, overdue_grace_days: int | None = 7) -> None:
    ref = await partner_ref(uow, partner_id)
    async with uow.system():
        before = await lock_credit(uow, partner_id)
        await uow.execute(
            """insert into public.b2b_credit_accounts
                 (partner_id, tenant_id, currency, credit_limit, status, payment_terms_days, overdue_grace_days,
                  updated_by)
               values (:p, :t, :c, :l, :s, :d, :g, :by)
               on conflict (partner_id) do update set credit_limit = excluded.credit_limit, status = excluded.status,
                 payment_terms_days = excluded.payment_terms_days, overdue_grace_days = excluded.overdue_grace_days,
                 updated_by = excluded.updated_by""",
            {"p": partner_id, "t": ref.tenant_id, "c": ref.currency, "l": credit_limit, "s": status,
             "d": payment_terms_days, "g": overdue_grace_days, "by": uow.principal.user_id if uow.principal else None})
    await audit.record(
        uow, action="credit.updated", resource_type="partner", resource_id=partner_id, tenant_id=ref.tenant_id,
        before={"credit_limit": str(before.credit_limit), "status": before.status,
                "payment_terms_days": before.payment_terms_days,
                "overdue_grace_days": before.overdue_grace_days} if before else None,
        after={"credit_limit": str(credit_limit), "status": status, "payment_terms_days": payment_terms_days,
               "overdue_grace_days": overdue_grace_days})
