"""White-label subscriptions: plans, a brand's subscription, and monthly bills (blueprint §4.5 "subscription billing").

A bill for a calendar month charges, per subscription in force during the month:
  * the monthly fee, prorated by day, with nothing for trial days;
  * a booking fee for each white-label booking ticketed outside the trial beyond the included allowance;
  * a percentage of those bookings' sales, converted into the bill currency.
Issued bills are posted to the platform ledger (Dr tenant_receivable / Cr subscription_revenue) and paid ones
clear the receivable (Dr bank_clearing).
"""

import calendar
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.jobs import job
from app.core.logging import get_logger
from app.core.runtime import runtime
from app.modules.ledger.service import credit, debit, post
from app.modules.notifications.service import queue_email
from app.modules.whitelabel.schemas import (
    BillOut,
    PlanIn,
    PlanOut,
    PlanUpdate,
    SubscriptionChange,
    SubscriptionOut,
)

log = get_logger(__name__)
ZERO = Decimal(0)
CENT = Decimal("0.01")
PAYMENT_DAYS = 14
PLATFORM_TENANT = UUID("00000000-0000-0000-0000-000000000001")


def today() -> date:
    return datetime.now(UTC).date()


def money(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------- plans --
PLAN_SQL = """
    select p.*, (select count(*) from public.tenant_subscriptions s
                 where s.plan_id = p.id and s.ends_on is null)::int as subscribers
    from public.subscription_plans p
"""


def _plan(r: Any) -> PlanOut:
    return PlanOut(**{**r._mapping, "currency": r.currency.strip()})


async def list_plans(uow: UnitOfWork) -> list[PlanOut]:
    async with uow.system():
        rows = (await uow.execute(PLAN_SQL + " order by p.is_active desc, p.monthly_fee")).all()
    return [_plan(r) for r in rows]


async def create_plan(uow: UnitOfWork, body: PlanIn) -> PlanOut:
    async with uow.system():
        if (await uow.execute("select 1 from public.subscription_plans where code = :c", {"c": body.code})).first():
            raise Conflict("A plan with that code exists", extra={"code": "plan_exists"})
        pid = (await uow.execute(
            """insert into public.subscription_plans (code, name, description, currency, monthly_fee, included_bookings,
                                                      booking_fee, sales_percent, max_custom_domains)
               values (:code, :name, :description, :currency, :monthly_fee, :included_bookings, :booking_fee,
                       :sales_percent, :max_custom_domains) returning id""", body.model_dump())).scalar_one()
        row = (await uow.execute(PLAN_SQL + " where p.id = :id", {"id": pid})).first()
    await audit.record(uow, action="subscription_plan.created", resource_type="subscription_plan", resource_id=pid,
                       after=body.model_dump(mode="json"))
    return _plan(row)


async def update_plan(uow: UnitOfWork, plan_id: UUID, body: PlanUpdate) -> PlanOut:
    """Name, description and availability only: prices are fixed once brands subscribe (make a new plan)."""
    changes = body.model_dump(exclude_unset=True)
    async with uow.system():
        if changes:
            sets = ", ".join(f"{k} = :{k}" for k in changes)
            await uow.execute(f"update public.subscription_plans set {sets} where id = :id", {**changes, "id": plan_id})
        row = (await uow.execute(PLAN_SQL + " where p.id = :id", {"id": plan_id})).first()
    if row is None:
        raise NotFound("Plan not found")
    await audit.record(uow, action="subscription_plan.updated", resource_type="subscription_plan",
                       resource_id=plan_id, after=changes)
    return _plan(row)


# ------------------------------------------------------------ subscriptions --
SUB_SQL = """
    select s.*, p.code as plan_code, p.name as plan_name from public.tenant_subscriptions s
    join public.subscription_plans p on p.id = s.plan_id
"""


def _sub(r: Any) -> SubscriptionOut:
    return SubscriptionOut(
        id=r.id, plan_code=r.plan_code, plan_name=r.plan_name, currency=r.currency.strip(), monthly_fee=r.monthly_fee,
        included_bookings=r.included_bookings, booking_fee=r.booking_fee, sales_percent=r.sales_percent,
        max_custom_domains=r.max_custom_domains, starts_on=r.starts_on, trial_ends_on=r.trial_ends_on,
        ends_on=r.ends_on, in_trial=r.trial_ends_on is not None and r.trial_ends_on >= today())


async def current_subscription(uow: UnitOfWork, tenant_id: UUID) -> SubscriptionOut | None:
    async with uow.system():
        row = (await uow.execute(SUB_SQL + " where s.tenant_id = :t and s.ends_on is null", {"t": tenant_id})).first()
    return _sub(row) if row else None


async def subscriptions(uow: UnitOfWork, tenant_id: UUID) -> list[SubscriptionOut]:
    async with uow.system():
        rows = (await uow.execute(SUB_SQL + " where s.tenant_id = :t order by s.starts_on desc, s.created_at desc",
                                  {"t": tenant_id})).all()
    return [_sub(r) for r in rows]


async def subscribe(uow: UnitOfWork, tenant_id: UUID, body: SubscriptionChange) -> SubscriptionOut:
    """Start a plan today. The current subscription (if any) ends yesterday; a change on its first day replaces it."""
    assert uow.principal is not None
    start = today()
    async with uow.system():
        kind = (await uow.execute("select kind::text from public.tenants where id = :t", {"t": tenant_id})).scalar()
        if kind is None:
            raise NotFound("Brand not found")
        if kind != "white_label":
            raise Unprocessable("Only white-label brands have subscriptions")
        plan = (await uow.execute("select * from public.subscription_plans where code = :c and is_active",
                                  {"c": body.plan_code})).first()
        if plan is None:
            raise NotFound("No active plan with that code")
        old = (await uow.execute(
            "select * from public.tenant_subscriptions where tenant_id = :t and ends_on is null for update",
            {"t": tenant_id})).first()
        if old is not None:
            await uow.execute("update public.tenant_subscriptions set ends_on = :e where id = :id",
                              {"e": start - timedelta(days=1), "id": old.id})
        sid = (await uow.execute(
            """insert into public.tenant_subscriptions
                 (tenant_id, plan_id, currency, monthly_fee, included_bookings, booking_fee, sales_percent,
                  max_custom_domains, starts_on, trial_ends_on, created_by)
               values (:t, :p, :cur, :fee, :inc, :bf, :pct, :dom, :s, :trial, :by) returning id""",
            {"t": tenant_id, "p": plan.id, "cur": plan.currency, "fee": plan.monthly_fee,
             "inc": plan.included_bookings, "bf": plan.booking_fee, "pct": plan.sales_percent,
             "dom": plan.max_custom_domains, "s": start,
             "trial": start + timedelta(days=body.trial_days - 1) if body.trial_days else None,
             "by": uow.principal.user_id})).scalar_one()
        row = (await uow.execute(SUB_SQL + " where s.id = :id", {"id": sid})).first()
    await audit.record(uow, action="tenant.subscribed", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, after={"plan": body.plan_code, "trial_days": body.trial_days,
                                                   "previous": str(old.plan_id) if old else None})
    return _sub(row)


# --------------------------------------------------------------- computation --
@dataclass
class Sub:
    id: UUID
    currency: str
    monthly_fee: Decimal
    included_bookings: int
    booking_fee: Decimal
    sales_percent: Decimal
    starts_on: date
    trial_ends_on: date | None
    ends_on: date | None


@dataclass
class Sale:
    day: date
    currency: str
    total: Decimal


@dataclass
class BillCalc:
    currency: str
    subscription_fee: Decimal = ZERO
    bookings: int = 0
    billable_bookings: int = 0
    booking_fees: Decimal = ZERO
    sales_volume: Decimal = ZERO
    sales_fees: Decimal = ZERO
    lines: list[dict[str, Any]] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        return self.subscription_fee + self.booking_fees + self.sales_fees


def compute_bill(subs: list[Sub], sales: list[Sale], first: date, last: date,
                 fx: dict[tuple[str, str], Decimal]) -> BillCalc:
    """Pure: the bill for [first, last] (a calendar month). Currency is the latest subscription's."""
    subs = sorted(subs, key=lambda s: s.starts_on)
    bill = BillCalc(currency=subs[-1].currency, bookings=len(sales))
    month_days = (last - first).days + 1

    def rate(cur: str) -> Decimal:
        if cur == bill.currency:
            return Decimal(1)
        if (cur, bill.currency) not in fx:
            raise Unprocessable(f"No exchange rate {cur}->{bill.currency}", extra={"code": "fx_missing"})
        return fx[(cur, bill.currency)]

    for s in subs:
        start, end = max(first, s.starts_on), min(last, s.ends_on or last)
        if start > end:
            continue
        paid_from = max(start, s.trial_ends_on + timedelta(days=1)) if s.trial_ends_on else start
        days = max(0, (end - paid_from).days + 1)
        sub_rate = rate(s.currency)
        fee = money(s.monthly_fee * sub_rate * days / month_days)
        mine = [x for x in sales if paid_from <= x.day <= end]
        billable = max(0, len(mine) - s.included_bookings)
        volume = money(sum((x.total * rate(x.currency) for x in mine), ZERO))
        booking_fees = money(s.booking_fee * sub_rate * billable)
        sales_fees = money(volume * s.sales_percent / 100)
        bill.subscription_fee += fee
        bill.billable_bookings += billable
        bill.booking_fees += booking_fees
        bill.sales_volume += volume
        bill.sales_fees += sales_fees
        bill.lines.append({"subscription_id": str(s.id), "from": start.isoformat(), "to": end.isoformat(),
                           "billable_days": days, "monthly_fee": str(s.monthly_fee), "currency": s.currency,
                           "fee": str(fee), "bookings": len(mine), "included": s.included_bookings,
                           "billable_bookings": billable, "booking_fees": str(booking_fees),
                           "sales_volume": str(volume), "sales_percent": str(s.sales_percent),
                           "sales_fees": str(sales_fees)})
    return bill


def month_bounds(month: str) -> tuple[date, date]:
    y, m = (int(x) for x in month.split("-"))
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


# -------------------------------------------------------------------- bills --
BILL_SQL = """
    select b.*, t.name as tenant_name from public.tenant_bills b join public.tenants t on t.id = b.tenant_id
"""


def _bill(r: Any) -> BillOut:
    status = "overdue" if r.status == "open" and r.due_date < today() else r.status
    return BillOut(**{**r._mapping, "currency": r.currency.strip(), "status": status})


async def bills(uow: UnitOfWork, *, tenant_id: UUID | None, status: str | None = None) -> list[BillOut]:
    async with uow.system():
        rows = (await uow.execute(
            BILL_SQL + """ where (cast(:t as uuid) is null or b.tenant_id = :t)
                           order by b.issue_date desc, b.bill_number desc""", {"t": tenant_id})).all()
    out = [_bill(r) for r in rows]
    return [b for b in out if status is None or b.status == status]


async def bill(uow: UnitOfWork, bill_id: UUID, tenant_id: UUID | None = None) -> BillOut:
    async with uow.system():
        r = (await uow.execute(BILL_SQL + " where b.id = :id", {"id": bill_id})).first()
    if r is None or (tenant_id is not None and r.tenant_id != tenant_id):
        raise NotFound("Bill not found")
    return _bill(r)


async def _issue(uow: UnitOfWork, tenant: Any, first: date, last: date, created_by: UUID | None) -> UUID | None:
    """Bill one brand for one month; None if already billed or nothing was in force."""
    if (await uow.execute("select 1 from public.tenant_bills where tenant_id = :t and period_from = :f",
                          {"t": tenant.id, "f": first})).first():
        return None
    subs = [Sub(**{k: getattr(r, k) for k in Sub.__dataclass_fields__} | {"currency": r.currency.strip()})
            for r in (await uow.execute(
                """select * from public.tenant_subscriptions where tenant_id = :t and starts_on <= :l
                     and (ends_on is null or ends_on >= :f)""", {"t": tenant.id, "f": first, "l": last})).all()]
    if not subs:
        return None
    # Bookings cancelled before the bill is issued are not charged; refunds reduce the sales volume.
    sales = [Sale(day=r.day, currency=r.currency.strip(), total=r.total) for r in (await uow.execute(
        """select (f.ticketed_at at time zone 'utc')::date as day, f.currency,
                  greatest(f.total_amount - f.refunded_amount, 0) as total
           from reporting.booking_facts f
           where f.tenant_id = :t and f.channel = 'white_label' and f.cancelled_at is null
             and f.ticketed_at >= cast(:f as date) and f.ticketed_at < cast(:l as date) + 1""",
        {"t": tenant.id, "f": first, "l": last})).all()]
    fx = {(r.base.strip(), r.quote.strip()): r.rate for r in (await uow.execute(
        "select distinct on (base, quote) base, quote, rate from public.fx_rates where valid_from <= now() "
        "order by base, quote, valid_from desc")).all()}
    calc = compute_bill(subs, sales, first, last, fx)
    bill_id = uuid.uuid4()
    txn = None
    if calc.total > 0:
        txn = await post(uow, tenant_id=PLATFORM_TENANT, kind="subscription_bill",
                         external_ref=f"tenant_bill:{bill_id}", currency=calc.currency,
                         description=f"{tenant.name} subscription {first:%Y-%m}",
                         lines=[debit("tenant_receivable", calc.total, tenant.id),
                                credit("subscription_revenue", calc.total)])
    issue = today()
    number = (await uow.execute(
        """insert into public.tenant_bills
             (id, tenant_id, period_from, period_to, issue_date, due_date, currency, subscription_fee, bookings,
              billable_bookings, booking_fees, sales_volume, sales_fees, total, details, status, paid_at,
              ledger_transaction_id, created_by)
           values (:id, :t, :f, :l, :i, :due, :cur, :sf, :n, :bn, :bf, :sv, :sl, :total, cast(:d as jsonb),
                   :st, :pa, :txn, :by)
           returning bill_number""",
        {"id": bill_id, "t": tenant.id, "f": first, "l": last, "i": issue, "due": issue + timedelta(days=PAYMENT_DAYS),
         "cur": calc.currency, "sf": calc.subscription_fee, "n": calc.bookings, "bn": calc.billable_bookings,
         "bf": calc.booking_fees, "sv": calc.sales_volume, "sl": calc.sales_fees, "total": calc.total,
         "d": json.dumps({"lines": calc.lines}), "st": "open" if calc.total > 0 else "paid",
         "pa": None if calc.total > 0 else datetime.now(UTC), "txn": txn, "by": created_by})).scalar_one()
    if calc.total > 0 and tenant.contact_email:
        await queue_email(uow, tenant_id=tenant.id, template="tenant_bill_issued", recipient=str(tenant.contact_email),
                          payload={"name": tenant.name, "bill_number": number, "period": f"{first:%B %Y}",
                                   "total": str(calc.total), "currency": calc.currency,
                                   "due_date": (issue + timedelta(days=PAYMENT_DAYS)).isoformat()},
                          dedupe_key=f"tenant-bill:{bill_id}")
    await audit.record(uow, action="tenant.billed", resource_type="tenant", resource_id=tenant.id, tenant_id=tenant.id,
                       after={"bill_number": number, "total": str(calc.total), "currency": calc.currency,
                              "period": f"{first:%Y-%m}"})
    return bill_id


async def run(uow: UnitOfWork, month: str, tenant_id: UUID | None, created_by: UUID | None) -> list[UUID]:
    first, last = month_bounds(month)
    if last >= today():
        raise Unprocessable("You can only bill a month that has ended", extra={"code": "month_not_ended"})
    ids = []
    async with uow.system():
        tenants = (await uow.execute(
            """select id, name, contact_email from public.tenants where kind = 'white_label'
                 and (cast(:t as uuid) is null or id = :t) order by code""", {"t": tenant_id})).all()
        if tenant_id is not None and not tenants:
            raise NotFound("Brand not found")
        for t in tenants:
            await uow.execute("select pg_advisory_xact_lock(hashtext('tenant_bill:' || :t))", {"t": str(t.id)})
            if (bid := await _issue(uow, t, first, last, created_by)) is not None:
                ids.append(bid)
    return ids


@job("tenants.monthly_bills")
async def monthly_bills() -> str:
    """Celery beat, 1st of each month: bill every brand for last month."""
    month = f"{today().replace(day=1) - timedelta(days=1):%Y-%m}"
    async with runtime().db.unit_of_work(None) as uow:
        ids = await run(uow, month, None, None)
    log.info("tenant_monthly_bills", month=month, bills=len(ids))
    return f"{len(ids)} bills"


async def mark_paid(uow: UnitOfWork, bill_id: UUID, reference: str) -> BillOut:
    assert uow.principal is not None
    async with uow.system():
        r = (await uow.execute("select * from public.tenant_bills where id = :id for update", {"id": bill_id})).first()
        if r is None:
            raise NotFound("Bill not found")
        if r.status != "open":
            raise Conflict("This bill is already paid", extra={"code": "bill_paid"})
        await post(uow, tenant_id=PLATFORM_TENANT, kind="subscription_payment",
                   external_ref=f"tenant_bill_paid:{bill_id}", description=f"Payment of {r.bill_number} ({reference})",
                   currency=r.currency.strip(),
                   lines=[debit("bank_clearing", r.total), credit("tenant_receivable", r.total, r.tenant_id)])
        await uow.execute(
            """update public.tenant_bills set status = 'paid', paid_at = now(), paid_reference = :ref, paid_by = :by
               where id = :id""", {"ref": reference.strip(), "by": uow.principal.user_id, "id": bill_id})
    await audit.record(uow, action="tenant.bill_paid", resource_type="tenant", resource_id=r.tenant_id,
                       tenant_id=r.tenant_id, after={"bill_number": r.bill_number, "reference": reference})
    await _lift_unpaid_suspension(uow, r.tenant_id)
    return await bill(uow, bill_id)


# ----------------------------------------------------------------- dunning --
REMINDER_DAYS = (1, 7, 14)     # days overdue on which the brand is reminded
SUSPEND_AFTER_DAYS = 30        # days overdue after which the storefront is suspended
UNPAID_REASON = "Unpaid subscription bill"


async def _lift_unpaid_suspension(uow: UnitOfWork, tenant_id: UUID) -> None:
    """Re-activate a brand we suspended for non-payment once nothing is overdue past the limit."""
    async with uow.system():
        t = (await uow.execute("select status, status_reason from public.tenants where id = :t",
                               {"t": tenant_id})).first()
        if t is None or t.status != "suspended" or not (t.status_reason or "").startswith(UNPAID_REASON):
            return
        if (await uow.execute(
                """select 1 from public.tenant_bills where tenant_id = :t and status = 'open'
                     and due_date < cast(:d as date) - cast(:n as int)""",
                {"t": tenant_id, "d": today(), "n": SUSPEND_AFTER_DAYS})).first():
            return
        await uow.execute("update public.tenants set status = 'active', status_reason = null where id = :t",
                          {"t": tenant_id})
    await audit.record(uow, action="tenant.activated", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, actor_type="system", after={"reason": "Overdue bills paid"})


async def dunning(uow: UnitOfWork, on: date | None = None, tenant_id: UUID | None = None) -> dict[str, int]:
    """Remind brands about overdue bills and suspend those overdue past the limit. Safe to re-run."""
    on = on or today()
    sent = suspended = 0
    async with uow.system():
        rows = (await uow.execute(
            """select b.*, t.name as tenant_name, t.contact_email, t.status as tenant_status
               from public.tenant_bills b join public.tenants t on t.id = b.tenant_id
               where b.status = 'open' and b.due_date < :d and (cast(:t as uuid) is null or b.tenant_id = :t)
               order by b.due_date""", {"d": on, "t": tenant_id})).all()
    for r in rows:
        days = (on - r.due_date).days
        if days in REMINDER_DAYS and r.contact_email:
            await queue_email(uow, tenant_id=r.tenant_id, template="tenant_bill_overdue",
                              recipient=str(r.contact_email),
                              payload={"name": r.tenant_name, "bill_number": r.bill_number, "days": str(days),
                                       "total": str(r.total), "currency": r.currency.strip(),
                                       "suspend_on": (r.due_date + timedelta(days=SUSPEND_AFTER_DAYS + 1)).isoformat()},
                              dedupe_key=f"tenant-bill-overdue:{r.id}:{days}")
            sent += 1
        if days > SUSPEND_AFTER_DAYS and r.tenant_status == "active":
            reason = f"{UNPAID_REASON} {r.bill_number} ({days} days overdue)"
            async with uow.system():
                await uow.execute(
                    "update public.tenants set status = 'suspended', status_reason = :r "
                    "where id = :t and status = 'active'",
                    {"r": reason, "t": r.tenant_id})
            await audit.record(uow, action="tenant.suspended", resource_type="tenant", resource_id=r.tenant_id,
                               tenant_id=r.tenant_id, actor_type="system", after={"reason": reason})
            suspended += 1
    return {"reminders": sent, "suspended": suspended}


@job("tenants.bill_dunning")
async def bill_dunning(on: str | None = None, tenant_id: str | None = None) -> str:
    """Celery beat, daily: overdue reminders and suspension for unpaid brand bills."""
    async with runtime().db.unit_of_work(None) as uow:
        out = await dunning(uow, date.fromisoformat(on) if on else None, UUID(tenant_id) if tenant_id else None)
    log.info("tenant_bill_dunning", **out)
    return f"{out['reminders']} reminders, {out['suspended']} suspended"


def bill_footer(status: str, total: str, number: str, due: date, paid_reference: str | None) -> str:
    if status == "paid":
        return f"Paid{f' ({paid_reference})' if paid_reference else ''}. Thank you."
    if status == "overdue":
        return f"Overdue. Please pay {total} now, quoting {number}."
    return f"Please pay {total} by {due}, quoting {number}."


def bill_pdf(b: BillOut, issuer: str = "Flyzenia") -> bytes:
    """The subscription bill as a PDF."""
    from app.core.pdf import bill_document

    def amt(v: str | Decimal) -> str:
        return f"{Decimal(v):,.2f} {b.currency}"

    lines: list[tuple[str, str]] = []
    for ln in b.details.get("lines", []):
        lines.append((f"Subscription {ln.get('from')} to {ln.get('to')} ({ln.get('billable_days')} paid days)",
                      amt(ln.get("fee", "0"))))
        if Decimal(ln.get("booking_fees", "0")):
            lines.append((f"Booking fees: {ln.get('billable_bookings')} of {ln.get('bookings')} bookings above "
                          f"{ln.get('included')} included", amt(ln["booking_fees"])))
        if Decimal(ln.get("sales_fees", "0")):
            lines.append((f"{ln.get('sales_percent')}% of sales of {amt(ln.get('sales_volume', '0'))}",
                          amt(ln["sales_fees"])))
    return bill_document(
        issuer=issuer, heading="SUBSCRIPTION BILL", number=b.bill_number, bill_to=[b.tenant_name],
        facts=[f"Number: {b.bill_number}", f"Issued: {b.issue_date}", f"Due: {b.due_date}",
               f"Period: {b.period_from} to {b.period_to}"],
        lines=lines, total=amt(b.total),
        footer=bill_footer(b.status, amt(b.total), b.bill_number, b.due_date, b.paid_reference))
