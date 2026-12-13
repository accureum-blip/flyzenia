"""White-label agency earnings and payouts (docs/AGENCY_CRM.md, part B).

The platform collects the customer's card payment, pays the supplier and owes the agency what its own pricing
rules added: the markup and the service fee. The pricing engine applies one markup and one service-fee rule per
booking, the agency's own rule winning over the platform's, so a component is the agency's when the rule that
priced it belongs to the agency's tenant.

* Ticketed: the agency's share is credited to agency_earnings_payable (in the ticketing entry, instead of
  markup_revenue / fee_revenue) and an 'earning' line is written.
* Cancelled after ticketing: the share of the earning matching the share of the payment refunded is taken back
      Dr agency_earnings_payable / Cr markup_revenue, fee_revenue
  and written as a 'reversal' line.
* Payout (staff, per currency): everything unpaid is settled. Open subscription bills in that currency are
  deducted first, oldest first, while they fit, and marked paid; the rest goes to the agency's bank:
      Dr agency_earnings_payable / Cr bank_clearing
"""

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound
from app.core.money import ZERO, round_money
from app.modules.ledger.service import credit, debit, post
from app.modules.whitelabel import billing
from app.modules.whitelabel.schemas import (
    AgencyBalance,
    AgencyEarningLine,
    AgencyEarningsPeriod,
    AgencyPayoutIn,
    AgencyPayoutOut,
    AgencyStatement,
)


async def agency_share(uow: UnitOfWork, b: Any) -> tuple[Decimal, Decimal]:
    """(markup, fees) of a booking owed to its white-label agency. b: booking + commercial snapshot row."""
    if b.sales_channel != "white_label" or b.partner_id is not None:
        return ZERO, ZERO
    ids = [r["id"] for r in (b.applied_rules or []) if r.get("kind") in ("markup", "service_fee")]
    if not ids:
        return ZERO, ZERO
    async with uow.system():
        owned = {r.kind for r in (await uow.execute(
            """select r.kind::text as kind from public.pricing_rules r
               join public.tenants t on t.id = r.tenant_id and t.kind = 'white_label'
               where r.id = any(cast(:ids as uuid[])) and r.tenant_id = :t""",
            {"ids": ids, "t": b.tenant_id})).all()}
    return (b.markup_amount if "markup" in owned else ZERO), (b.fees_amount if "service_fee" in owned else ZERO)


async def on_ticketed(uow: UnitOfWork, b: Any, markup: Decimal, fees: Decimal) -> None:
    """Record the agency's earning (the ledger credit is part of the ticketing entry). Idempotent per booking."""
    if markup + fees == ZERO:
        return
    async with uow.system():
        await uow.execute(
            """insert into public.tenant_earnings (tenant_id, booking_id, kind, currency, markup_amount, fees_amount,
                                                   amount)
               values (:t, :b, 'earning', :c, :m, :f, :a) on conflict (booking_id, kind) do nothing""",
            {"t": b.tenant_id, "b": b.id, "c": b.currency, "m": markup, "f": fees, "a": markup + fees})


async def on_cancelled(uow: UnitOfWork, b: Any, refund_share: Decimal) -> Decimal:
    """Take back the refunded share of the agency's earning on a ticketed booking. Returns the amount taken back."""
    share = min(max(refund_share, ZERO), Decimal(1))
    if share <= ZERO:
        return ZERO
    async with uow.system():
        e = (await uow.execute(
            "select markup_amount, fees_amount from public.tenant_earnings where booking_id = :b and kind = 'earning'",
            {"b": b.id})).first()
        if e is None:
            return ZERO
        markup, fees = round_money(e.markup_amount * share, b.currency), round_money(e.fees_amount * share, b.currency)
        if markup + fees == ZERO:
            return ZERO
        inserted = (await uow.execute(
            """insert into public.tenant_earnings (tenant_id, booking_id, kind, currency, markup_amount, fees_amount,
                                                   amount, refund_share)
               values (:t, :b, 'reversal', :c, :m, :f, :a, :s) on conflict (booking_id, kind) do nothing
               returning id""",
            {"t": b.tenant_id, "b": b.id, "c": b.currency, "m": -markup, "f": -fees, "a": -(markup + fees),
             "s": share})).first()
        if inserted is None:
            return ZERO
        await post(uow, tenant_id=b.tenant_id, kind="agency_earning_reversal", external_ref=f"agency_reversal:{b.id}",
                   description=f"Agency earning taken back: {b.reference} refunded ({share:.0%})",
                   currency=b.currency, booking_id=b.id,
                   lines=[debit("agency_earnings_payable", markup + fees, b.tenant_id),
                          credit("markup_revenue", markup), credit("fee_revenue", fees)],
                   metadata={"refund_share": str(share)})
    return markup + fees


# ------------------------------------------------------------------- reading --
def _fit_bills(owed: Decimal, bills: list[Any]) -> list[Any]:
    """Open bills to settle from a payout: oldest first, while they fit in what is owed."""
    out, left = [], owed
    for bill in bills:
        if bill.total <= left:
            out.append(bill)
            left -= bill.total
    return out


async def _open_bills(uow: UnitOfWork, tenant_id: UUID, currency: str) -> list[Any]:
    return list((await uow.execute(
        """select id, bill_number, total from public.tenant_bills
           where tenant_id = :t and status = 'open' and currency = :c order by due_date, bill_number""",
        {"t": tenant_id, "c": currency})).all())


async def balances(uow: UnitOfWork, tenant_id: UUID | None = None) -> list[AgencyBalance]:
    """What each agency is owed now, per currency."""
    out = []
    async with uow.system():
        rows = (await uow.execute(
            """select e.tenant_id, t.name as tenant_name, e.currency, sum(e.amount) as owed, count(*) as lines
               from public.tenant_earnings e join public.tenants t on t.id = e.tenant_id
               where e.payout_id is null and (cast(:t as uuid) is null or e.tenant_id = :t)
               group by e.tenant_id, t.name, e.currency order by t.name, e.currency""", {"t": tenant_id})).all()
        for r in rows:
            bills = await _open_bills(uow, r.tenant_id, r.currency.strip())
            fit = _fit_bills(r.owed, bills) if r.owed > ZERO else []
            out.append(AgencyBalance(
                tenant_id=r.tenant_id, tenant_name=r.tenant_name, currency=r.currency.strip(), owed=r.owed,
                open_bills=sum((b.total for b in bills), ZERO),
                net_payable=max(r.owed - sum((b.total for b in fit), ZERO), ZERO), unpaid_lines=r.lines))
    return out


def _line(r: Any) -> AgencyEarningLine:
    return AgencyEarningLine(id=r.id, booking_id=r.booking_id, booking_reference=r.reference, kind=r.kind,
                       currency=r.currency.strip(), markup_amount=r.markup_amount, fees_amount=r.fees_amount,
                       amount=r.amount, refund_share=r.refund_share, created_at=r.created_at, payout_id=r.payout_id,
                       payout_number=r.payout_number)


async def statement(uow: UnitOfWork, tenant_id: UUID, first: date, last: date) -> AgencyStatement:
    """Earnings, refunds, bills and payouts in a period, plus what is owed now."""
    p = {"t": tenant_id, "f": first, "l": last}

    def within(alias: str) -> str:
        return f"{alias}.created_at >= cast(:f as date) and {alias}.created_at < cast(:l as date) + 1"

    async with uow.system():
        lines = (await uow.execute(
            f"""select e.*, b.reference, p.payout_number from public.tenant_earnings e
                join public.bookings b on b.id = e.booking_id
                left join public.tenant_payouts p on p.id = e.payout_id
                where e.tenant_id = :t and {within('e')} order by e.created_at desc, e.kind""", p)).all()
        bills = {r.currency.strip(): r.total for r in (await uow.execute(
            """select currency, sum(total) as total from public.tenant_bills
               where tenant_id = :t and issue_date between :f and :l group by currency""", p)).all()}
        paid = {r.currency.strip(): r.total for r in (await uow.execute(
            f"""select p.currency, sum(p.amount) as total from public.tenant_payouts p
                where p.tenant_id = :t and {within('p')} group by p.currency""", p)).all()}
    period: dict[str, dict[str, Any]] = {}
    for r in lines:
        x = period.setdefault(r.currency.strip(), {"bookings": set(), "earned": ZERO, "reversed": ZERO})
        if r.kind == "earning":
            x["bookings"].add(r.booking_id)
            x["earned"] += r.amount
        else:
            x["reversed"] -= r.amount
    for cur in {*bills, *paid}:
        period.setdefault(cur, {"bookings": set(), "earned": ZERO, "reversed": ZERO})
    return AgencyStatement(
        period_from=first, period_to=last, balances=await balances(uow, tenant_id), lines=[_line(r) for r in lines],
        period=[AgencyEarningsPeriod(currency=c, bookings=len(x["bookings"]), earned=x["earned"],
                                     reversed=x["reversed"], net=x["earned"] - x["reversed"], bills=bills.get(c, ZERO),
                                     paid_out=paid.get(c, ZERO))
                for c, x in sorted(period.items())])


async def payouts(uow: UnitOfWork, tenant_id: UUID | None = None,
                  payout_id: UUID | None = None) -> list[AgencyPayoutOut]:
    async with uow.system():
        rows = (await uow.execute(
            """select p.*, t.name as tenant_name, u.full_name as created_by_name,
                      (select count(*) from public.tenant_earnings e where e.payout_id = p.id) as lines,
                      coalesce((select array_agg(b.bill_number order by b.bill_number) from public.tenant_bills b
                                where b.id = any(p.bill_ids)), '{}') as bill_numbers
               from public.tenant_payouts p join public.tenants t on t.id = p.tenant_id
               left join public.user_profiles u on u.id = p.created_by
               where (cast(:t as uuid) is null or p.tenant_id = :t) and (cast(:p as uuid) is null or p.id = :p)
               order by p.created_at desc limit 500""", {"t": tenant_id, "p": payout_id})).all()
    return [AgencyPayoutOut(id=r.id, payout_number=r.payout_number, tenant_id=r.tenant_id, tenant_name=r.tenant_name,
                      currency=r.currency.strip(), earnings_amount=r.earnings_amount, bills_offset=r.bills_offset,
                      amount=r.amount, bill_numbers=list(r.bill_numbers), lines=r.lines, reference=r.reference,
                      note=r.note, created_at=r.created_at, created_by_name=r.created_by_name) for r in rows]


# -------------------------------------------------------------------- payout --
async def pay_out(uow: UnitOfWork, tenant_id: UUID, body: AgencyPayoutIn) -> AgencyPayoutOut:
    """Settle everything owed in one currency: open bills that fit are deducted and marked paid, the rest is
    recorded as sent to the agency's bank under the given transfer reference."""
    assert uow.principal is not None
    currency = body.currency.upper()
    async with uow.system():
        if (await uow.execute("select 1 from public.tenants where id = :t and kind = 'white_label'",
                              {"t": tenant_id})).first() is None:
            raise NotFound("Brand not found")
        await uow.execute("select pg_advisory_xact_lock(hashtext('tenant_payout:' || :t))", {"t": str(tenant_id)})
        unpaid = (await uow.execute(
            """select id, amount from public.tenant_earnings
               where tenant_id = :t and currency = :c and payout_id is null for update""",
            {"t": tenant_id, "c": currency})).all()
        owed = sum((r.amount for r in unpaid), ZERO)
        if owed <= ZERO:
            raise Conflict(f"Nothing is owed to this agency in {currency}", extra={"code": "nothing_to_pay"})
        fit = _fit_bills(owed, await _open_bills(uow, tenant_id, currency))
        offset = sum((b.total for b in fit), ZERO)
        payout_id = uuid4()
        number = (await uow.execute(
            "select 'PAY-' || lpad(nextval('public.tenant_payout_seq')::text, 6, '0')")).scalar_one()
        txn = await post(uow, tenant_id=tenant_id, kind="agency_payout", external_ref=f"agency_payout:{payout_id}",
                         description=f"Agency payout {number} ({body.reference.strip()})", currency=currency,
                         lines=[debit("agency_earnings_payable", owed, tenant_id), credit("bank_clearing", owed)],
                         metadata={"bills_offset": str(offset), "sent": str(owed - offset)})
        await uow.execute(
            """insert into public.tenant_payouts (id, payout_number, tenant_id, currency, earnings_amount,
                                                  bills_offset, amount, bill_ids, reference, note,
                                                  ledger_transaction_id, created_by)
               values (:id, :n, :t, :c, :e, :o, :a, cast(:bills as uuid[]), :ref, :note, :txn, :by)""",
            {"id": payout_id, "n": number, "t": tenant_id, "c": currency, "e": owed, "o": offset, "a": owed - offset,
             "bills": [str(b.id) for b in fit], "ref": body.reference.strip(), "note": body.note, "txn": txn,
             "by": uow.principal.user_id})
        await uow.execute("update public.tenant_earnings set payout_id = :p where id = any(cast(:ids as uuid[]))",
                          {"p": payout_id, "ids": [str(r.id) for r in unpaid]})
    for b in fit:
        await billing.mark_paid(uow, b.id, f"Deducted from payout {number}")
    await audit.record(uow, action="tenant.payout", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, after={"payout_number": number, "currency": currency,
                                                   "earnings": str(owed), "bills_offset": str(offset),
                                                   "amount": str(owed - offset), "reference": body.reference})
    return (await payouts(uow, payout_id=payout_id))[0]
