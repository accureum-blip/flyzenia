"""Partner earnings: commission and agency markup (blueprint §9.4, §10).

* Commission is earned when a partner booking is ticketed:
      Dr commission_expense / Cr partner_earnings_payable*
  and reversed if the booking is later cancelled, in proportion to the share of the payment refunded
  (nothing refunded: the commission stays earned). A reversal after payout is clawed back from the
  next payout; the part kept before payout is paid with it.
* Agency markup on a card booking was collected by the platform from the
  customer, so it is owed to the partner (posted with the ticketing entry).
  On wallet/credit bookings the partner collects its markup itself.
* Reseller markup: each upstream partner's markup on a downstream sale is owed to
  it when the booking is ticketed (posted with the ticketing entry). Like the
  agency markup it stays earned if the booking is later cancelled.
* A payout moves what is owed into the partner's wallet:
      Dr partner_earnings_payable* / Cr partner_wallet*
"""

from collections.abc import Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict
from app.core.money import ZERO
from app.modules.funds.accounts import WALLET, _log, _post, lock_wallet, partner_ref
from app.modules.ledger.service import credit, debit


async def on_ticketed(uow: UnitOfWork, b: Any, *, commission: Decimal, agency_markup: Decimal,
                      payment_method: str, reseller_markups: Sequence[tuple[UUID, Decimal]] = ()) -> None:
    """b: booking row (id, reference, tenant_id, partner_id, currency). Idempotent per booking."""
    if b.partner_id is None:
        return
    ref = await partner_ref(uow, b.partner_id)
    async with uow.system():
        if commission > ZERO:
            inserted = (await uow.execute(
                """insert into public.b2b_earnings (partner_id, tenant_id, booking_id, kind, currency, amount)
                   values (:p, :t, :b, 'commission', :c, :a)
                   on conflict (booking_id, kind, partner_id) do nothing returning id""",
                {"p": b.partner_id, "t": b.tenant_id, "b": b.id, "c": ref.currency, "a": commission})).first()
            if inserted:
                await _post(uow, ref, "commission", f"commission:{b.id}", f"Commission on {b.reference}",
                            [debit("commission_expense", commission),
                             credit("partner_earnings_payable", commission, b.partner_id)], booking_id=b.id)
        if agency_markup > ZERO and payment_method == "card":
            await uow.execute(
                """insert into public.b2b_earnings (partner_id, tenant_id, booking_id, kind, currency, amount)
                   values (:p, :t, :b, 'agency_markup', :c, :a)
                   on conflict (booking_id, kind, partner_id) do nothing""",
                {"p": b.partner_id, "t": b.tenant_id, "b": b.id, "c": ref.currency, "a": agency_markup})
        for upstream, amount in reseller_markups:
            if amount > ZERO:
                await uow.execute(
                    """insert into public.b2b_earnings (partner_id, tenant_id, booking_id, kind, currency, amount)
                       values (:p, :t, :b, 'reseller_markup', :c, :a)
                       on conflict (booking_id, kind, partner_id) do nothing""",
                    {"p": upstream, "t": b.tenant_id, "b": b.id, "c": b.currency, "a": amount})


async def on_cancelled(uow: UnitOfWork, b: Any, refund_share: Decimal = Decimal(1)) -> Decimal:
    """Take back commission on a booking cancelled after ticketing, in proportion to the refund
    (refund_share = refunded / paid, 0..1). The agency's own markup stays earned. Returns the amount reversed."""
    if b.partner_id is None:
        return ZERO
    share = min(max(refund_share, ZERO), Decimal(1))
    ref = await partner_ref(uow, b.partner_id)
    async with uow.system():
        row = (await uow.execute(
            """select id, amount from public.b2b_earnings
               where booking_id = :b and kind = 'commission' and status in ('earned', 'paid') for update""",
            {"b": b.id})).first()
        if row is None:
            return ZERO
        reversal = (row.amount * share).quantize(Decimal("0.01"))
        if reversal <= ZERO:
            return ZERO
        await uow.execute(
            """update public.b2b_earnings set status = 'reversed', reversed_at = now(), reversed_amount = :r
               where id = :id""", {"r": reversal, "id": row.id})
        what = "reversed" if reversal == row.amount else f"partly reversed ({share:.0%} refunded)"
        await _post(uow, ref, "commission_reversal", f"commission_reversal:{b.id}",
                    f"Commission {what}: {b.reference} cancelled",
                    [debit("partner_earnings_payable", reversal, b.partner_id),
                     credit("commission_expense", reversal)], booking_id=b.id,
                    metadata={"commission": str(row.amount), "refund_share": str(share)})
    return reversal


async def payable(uow: UnitOfWork, partner_id: UUID) -> Decimal:
    """Owed to the partner now: unpaid earnings less paid-then-reversed amounts not yet clawed back."""
    async with uow.system():
        return (await uow.execute(
            """select coalesce(sum(case when status = 'earned' then amount
                                        -- reversed before payout: the kept part is still owed
                                        when status = 'reversed' and paid_at is null then amount - reversed_amount
                                        -- reversed after payout: claw the reversed part back
                                        when status = 'reversed' and clawback_payout_id is null
                                             then -reversed_amount
                                        else 0 end), 0)
               from public.b2b_earnings where partner_id = :p""", {"p": partner_id})).scalar_one()


async def payout(uow: UnitOfWork, partner_id: UUID) -> tuple[UUID, Decimal]:
    """Pay everything owed into the partner's wallet."""
    ref = await partner_ref(uow, partner_id)
    async with uow.system():
        await lock_wallet(uow, ref)
        await uow.execute("select id from public.b2b_earnings where partner_id = :p and "
                          "(status = 'earned' or (status = 'reversed' and clawback_payout_id is null)) for update",
                          {"p": partner_id})
        amount = await payable(uow, partner_id)
        if amount <= ZERO:
            raise Conflict("Nothing is owed to this partner", extra={"code": "nothing_to_pay"})
        txn = await _post(uow, ref, "earnings_payout", f"payout:{uuid4()}", "Commission and markup paid to wallet",
                          [debit("partner_earnings_payable", amount, partner_id),
                           credit("partner_wallet", amount, partner_id)])
        await uow.execute("update public.b2b_wallets set balance = balance + :a where partner_id = :p",
                          {"a": amount, "p": partner_id})
        fid = await _log(uow, ref, WALLET, "earnings_payout", amount, ledger_txn=txn, note="Earnings payout")
        await uow.execute("update public.b2b_earnings set status = 'paid', paid_at = now(), payout_id = :f "
                          "where partner_id = :p and status = 'earned'", {"f": fid, "p": partner_id})
        await uow.execute("update public.b2b_earnings set clawback_payout_id = :f where partner_id = :p "
                          "and status = 'reversed' and paid_at is not null and clawback_payout_id is null",
                          {"f": fid, "p": partner_id})
        # Partly reversed before payout: the kept part is paid now, and the reversal is settled with it.
        await uow.execute("update public.b2b_earnings set paid_at = now(), payout_id = :f, clawback_payout_id = :f "
                          "where partner_id = :p and status = 'reversed' and paid_at is null "
                          "and reversed_amount < amount", {"f": fid, "p": partner_id})
    await audit.record(uow, action="earnings.paid_out", resource_type="partner", resource_id=partner_id,
                       tenant_id=ref.tenant_id, metadata={"amount": str(amount), "funds_transaction_id": str(fid)})
    return fid, amount
