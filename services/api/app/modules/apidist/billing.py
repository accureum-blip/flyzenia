"""Monthly API bills (blueprint §4.6 "usage metering → billing").

A bill for a calendar month charges, per subscription in force during the month:
  * the monthly fee, prorated by day;
  * requests above the included allowance (prorated by day), per 1,000 requests;
  * a booking fee for each of the client's bookings ticketed in that part of the month.
Issued bills are posted to the platform ledger (Dr api_receivable / Cr api_revenue) and paid ones clear the
receivable (Dr bank_clearing). Usage is flushed from Redis before billing.
"""

import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.jobs import job
from app.core.logging import get_logger
from app.core.runtime import runtime
from app.modules.apidist import usage
from app.modules.apidist.schemas import ApiBillOut
from app.modules.ledger.service import credit, debit, post
from app.modules.notifications.service import queue_email
from app.modules.whitelabel.billing import PAYMENT_DAYS, PLATFORM_TENANT, ZERO, money, month_bounds, today

log = get_logger(__name__)


@dataclass
class ApiSub:
    id: UUID
    currency: str
    monthly_fee: Decimal
    included_requests: int
    overage_per_1000: Decimal
    booking_fee: Decimal
    starts_on: date
    ends_on: date | None


@dataclass
class ApiBillCalc:
    currency: str
    subscription_fee: Decimal = ZERO
    requests: int = 0
    billable_requests: int = 0
    request_fees: Decimal = ZERO
    bookings: int = 0
    booking_fees: Decimal = ZERO
    lines: list[dict[str, Any]] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        return self.subscription_fee + self.request_fees + self.booking_fees


def compute_api_bill(subs: list[ApiSub], requests_by_day: dict[date, int], ticketed_days: list[date], first: date,
                     last: date, fx: dict[tuple[str, str], Decimal]) -> ApiBillCalc:
    """Pure: the bill for [first, last]. The currency is the latest subscription's."""
    subs = sorted(subs, key=lambda s: s.starts_on)
    bill = ApiBillCalc(currency=subs[-1].currency)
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
        days = (end - start).days + 1
        r = rate(s.currency)
        fee = money(s.monthly_fee * r * days / month_days)
        included = s.included_requests * days // month_days
        requests = sum(n for d, n in requests_by_day.items() if start <= d <= end)
        billable = max(0, requests - included)
        request_fees = money(s.overage_per_1000 * r * billable / 1000)
        bookings = sum(1 for d in ticketed_days if start <= d <= end)
        booking_fees = money(s.booking_fee * r * bookings)
        bill.subscription_fee += fee
        bill.requests += requests
        bill.billable_requests += billable
        bill.request_fees += request_fees
        bill.bookings += bookings
        bill.booking_fees += booking_fees
        bill.lines.append({"subscription_id": str(s.id), "from": start.isoformat(), "to": end.isoformat(),
                           "days": days, "monthly_fee": str(s.monthly_fee), "currency": s.currency, "fee": str(fee),
                           "requests": requests, "included_requests": included, "billable_requests": billable,
                           "overage_per_1000": str(s.overage_per_1000), "request_fees": str(request_fees),
                           "bookings": bookings, "booking_fee": str(s.booking_fee),
                           "booking_fees": str(booking_fees)})
    return bill


BILL_SQL = """
    select b.*, c.name as client_name, coalesce(p.trading_name, p.legal_name) as partner_name
    from public.api_bills b join public.api_clients c on c.id = b.api_client_id
    join public.b2b_partners p on p.id = b.partner_id
"""


def _bill(r: Any) -> ApiBillOut:
    status = "overdue" if r.status == "open" and r.due_date < today() else r.status
    return ApiBillOut(**{**r._mapping, "currency": r.currency.strip(), "status": status})


async def bills(uow: UnitOfWork, *, client_id: UUID | None = None, status: str | None = None) -> list[ApiBillOut]:
    async with uow.system():
        rows = (await uow.execute(
            BILL_SQL + """ where (cast(:c as uuid) is null or b.api_client_id = :c)
                           order by b.issue_date desc, b.bill_number desc""", {"c": client_id})).all()
    out = [_bill(r) for r in rows]
    return [b for b in out if status is None or b.status == status]


async def _issue(uow: UnitOfWork, client: Any, first: date, last: date, created_by: UUID | None) -> UUID | None:
    if (await uow.execute("select 1 from public.api_bills where api_client_id = :c and period_from = :f",
                          {"c": client.id, "f": first})).first():
        return None
    subs = [ApiSub(**{k: getattr(r, k) for k in ApiSub.__dataclass_fields__} | {"currency": r.currency.strip()})
            for r in (await uow.execute(
                """select * from public.api_subscriptions where api_client_id = :c and starts_on <= :l
                     and (ends_on is null or ends_on >= :f)""", {"c": client.id, "f": first, "l": last})).all()]
    if not subs:
        return None
    requests = {r.day: int(r.requests) for r in (await uow.execute(
        "select day, requests from public.api_usage_daily where api_client_id = :c and day between :f and :l",
        {"c": client.id, "f": first, "l": last})).all()}
    ticketed = [r.day for r in (await uow.execute(
        """select (ticketed_at at time zone 'utc')::date as day from public.bookings
           where api_client_id = :c and ticketed_at >= cast(:f as date) and ticketed_at < cast(:l as date) + 1""",
        {"c": client.id, "f": first, "l": last})).all()]
    fx = {(r.base.strip(), r.quote.strip()): r.rate for r in (await uow.execute(
        "select distinct on (base, quote) base, quote, rate from public.fx_rates where valid_from <= now() "
        "order by base, quote, valid_from desc")).all()}
    calc = compute_api_bill(subs, requests, ticketed, first, last, fx)
    bill_id = uuid.uuid4()
    txn = None
    if calc.total > 0:
        txn = await post(uow, tenant_id=PLATFORM_TENANT, kind="api_bill", external_ref=f"api_bill:{bill_id}",
                         currency=calc.currency, description=f"{client.name} API usage {first:%Y-%m}",
                         lines=[debit("api_receivable", calc.total, client.id), credit("api_revenue", calc.total)])
    issue = today()
    due = issue + timedelta(days=PAYMENT_DAYS)
    number = (await uow.execute(
        """insert into public.api_bills
             (id, api_client_id, partner_id, period_from, period_to, issue_date, due_date, currency, subscription_fee,
              requests, billable_requests, request_fees, bookings, booking_fees, total, details, status, paid_at,
              ledger_transaction_id, created_by)
           values (:id, :c, :p, :f, :l, :i, :due, :cur, :sf, :rq, :brq, :rf, :bk, :bf, :total, cast(:d as jsonb),
                   :st, :pa, :txn, :by)
           returning bill_number""",
        {"id": bill_id, "c": client.id, "p": client.partner_id, "f": first, "l": last, "i": issue, "due": due,
         "cur": calc.currency, "sf": calc.subscription_fee, "rq": calc.requests, "brq": calc.billable_requests,
         "rf": calc.request_fees, "bk": calc.bookings, "bf": calc.booking_fees, "total": calc.total,
         "d": json.dumps({"lines": calc.lines}), "st": "open" if calc.total > 0 else "paid",
         "pa": None if calc.total > 0 else datetime.now(UTC), "txn": txn, "by": created_by})).scalar_one()
    if calc.total > 0:
        await queue_email(uow, tenant_id=client.tenant_id, template="api_bill_issued",
                          recipient=str(client.contact_email),
                          payload={"client": client.name, "bill_number": number, "period": f"{first:%B %Y}",
                                   "requests": f"{calc.requests:,}", "total": str(calc.total),
                                   "currency": calc.currency, "due_date": due.isoformat()},
                          dedupe_key=f"api-bill:{bill_id}")
    await audit.record(uow, action="api_client.billed", resource_type="api_client", resource_id=client.id,
                       after={"bill_number": number, "total": str(calc.total), "currency": calc.currency,
                              "period": f"{first:%Y-%m}"})
    return bill_id


async def run(uow: UnitOfWork, month: str, client_id: UUID | None, created_by: UUID | None) -> list[UUID]:
    first, last = month_bounds(month)
    if last >= today():
        raise Unprocessable("You can only bill a month that has ended", extra={"code": "month_not_ended"})
    await usage.flush(uow, client_id)
    ids = []
    async with uow.system():
        clients = (await uow.execute(
            """select id, name, partner_id, tenant_id, contact_email from public.api_clients
               where cast(:c as uuid) is null or id = :c order by created_at""", {"c": client_id})).all()
        if client_id is not None and not clients:
            raise NotFound("API client not found")
        for c in clients:
            await uow.execute("select pg_advisory_xact_lock(hashtext('api_bill:' || :c))", {"c": str(c.id)})
            if (bid := await _issue(uow, c, first, last, created_by)) is not None:
                ids.append(bid)
    return ids


@job("apidist.monthly_bills")
async def monthly_bills() -> str:
    """Celery beat, 1st of each month: bill every API client for last month."""
    month = f"{today().replace(day=1) - timedelta(days=1):%Y-%m}"
    async with runtime().db.unit_of_work(None) as uow:
        ids = await run(uow, month, None, None)
    log.info("api_monthly_bills", month=month, bills=len(ids))
    return f"{len(ids)} bills"


async def mark_paid(uow: UnitOfWork, bill_id: UUID, reference: str) -> ApiBillOut:
    assert uow.principal is not None
    async with uow.system():
        r = (await uow.execute("select * from public.api_bills where id = :id for update", {"id": bill_id})).first()
        if r is None:
            raise NotFound("Bill not found")
        if r.status != "open":
            raise Conflict("This bill is already paid", extra={"code": "bill_paid"})
        await post(uow, tenant_id=PLATFORM_TENANT, kind="api_bill_payment", external_ref=f"api_bill_paid:{bill_id}",
                   description=f"Payment of {r.bill_number} ({reference})", currency=r.currency.strip(),
                   lines=[debit("bank_clearing", r.total), credit("api_receivable", r.total, r.api_client_id)])
        await uow.execute(
            """update public.api_bills set status = 'paid', paid_at = now(), paid_reference = :ref, paid_by = :by
               where id = :id""", {"ref": reference.strip(), "by": uow.principal.user_id, "id": bill_id})
        row = (await uow.execute(BILL_SQL + " where b.id = :id", {"id": bill_id})).one()
    await audit.record(uow, action="api_client.bill_paid", resource_type="api_client", resource_id=r.api_client_id,
                       after={"bill_number": r.bill_number, "reference": reference})
    return _bill(row)
