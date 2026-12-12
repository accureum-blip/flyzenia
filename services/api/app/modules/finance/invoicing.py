"""Invoices and statements for partners trading on credit (blueprint §10, P6).

* Billing run: every credit capture (a booking charged on account) and refund to credit not yet billed, up to
  `period_to`, goes on one invoice per partner. Each funds movement is billed exactly once.
* Settlements (and credit notes, i.e. invoices with a negative total) are applied to invoices oldest first.
  Paid / partially paid / overdue status and ageing are computed from that, never stored.
* Consistency: outstanding - unapplied + unbilled == credit used on the account.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.jobs import job
from app.core.logging import get_logger
from app.core.money import ZERO
from app.core.runtime import runtime
from app.modules.finance.schemas import (
    AccountStatement,
    AgeingRow,
    CreditNoteIn,
    CreditNoteOut,
    InvoiceDetail,
    InvoiceLineOut,
    InvoiceSummary,
    StatementEntry,
)
from app.modules.notifications.service import queue_email

log = get_logger(__name__)
FAR_FUTURE = datetime(9999, 1, 1, tzinfo=UTC)


def today() -> date:
    return datetime.now(UTC).date()


INVOICE_SQL = """
    select i.id, i.invoice_number, i.partner_id, p.partner_code, coalesce(p.trading_name, p.legal_name) as partner_name,
           i.period_from, i.period_to, i.issue_date, i.due_date, i.currency, i.charges, i.credits, i.total,
           i.line_count
    from public.invoices i join public.b2b_partners p on p.id = i.partner_id
"""

UNBILLED_SQL = """
    select f.id, f.kind::text as kind, f.amount, f.booking_id, f.created_at
    from public.b2b_funds_transactions f
    where f.partner_id = :p and f.account = 'credit' and f.kind in ('capture', 'refund')
      and f.created_at < :end
      and not exists (select 1 from public.invoice_lines l where l.funds_transaction_id = f.id)
    order by f.created_at, f.id
"""


# ----------------------------------------------------------------- matching --
@dataclass
class Allocation:
    paid: Decimal
    outstanding: Decimal
    status: str
    days_overdue: int
    credited: Decimal = ZERO


def allocate(invoices: list[Any], payments: Decimal, as_of: date,
             credited: dict[UUID, Decimal] | None = None) -> tuple[dict[UUID, Allocation], Decimal]:
    """Apply payments and negative invoices to positive invoices, oldest first. Credit notes (`credited`, per
    invoice) come off their own invoice before any payment. Returns (per invoice, unapplied)."""
    credited = credited or {}
    pool = payments + sum((-i.total for i in invoices if i.total < 0), ZERO)
    out: dict[UUID, Allocation] = {}
    for i in sorted(invoices, key=lambda x: (x.issue_date, x.invoice_number)):
        if i.total <= 0:
            out[i.id] = Allocation(paid=ZERO, outstanding=ZERO, status="credit_note", days_overdue=0)
            continue
        cn = min(credited.get(i.id, ZERO), i.total)
        due = i.total - cn
        paid = min(due, pool)
        pool -= paid
        left = due - paid
        overdue = (as_of - i.due_date).days if left > 0 and i.due_date < as_of else 0
        status = ("credited" if cn == i.total else "paid" if left == 0 else "overdue" if overdue > 0
                  else "partially_paid" if paid > 0 or cn > 0 else "open")
        out[i.id] = Allocation(paid=paid, outstanding=left, status=status, days_overdue=overdue, credited=cn)
    return out, pool


async def _invoices(uow: UnitOfWork, partner_id: UUID) -> list[Any]:
    return list((await uow.execute(INVOICE_SQL + " where i.partner_id = :p order by i.issue_date, i.invoice_number",
                                   {"p": partner_id})).all())


async def _settled(uow: UnitOfWork, partner_id: UUID, before: date | None = None) -> Decimal:
    return (await uow.execute(
        """select coalesce(sum(amount), 0) from public.b2b_funds_transactions
           where partner_id = :p and account = 'credit' and kind = 'settlement'
             and (cast(:b as date) is null or created_at < cast(:b as date))""",
        {"p": partner_id, "b": before})).scalar_one()


async def _credited(uow: UnitOfWork, partner_id: UUID) -> dict[UUID, Decimal]:
    rows = await uow.execute("select invoice_id, sum(amount) as amount from public.credit_notes where partner_id = :p "
                             "group by invoice_id", {"p": partner_id})
    return {r.invoice_id: r.amount for r in rows}


async def _allocate(uow: UnitOfWork, partner_id: UUID, invoices: list[Any],
                    as_of: date) -> tuple[dict[UUID, Allocation], Decimal]:
    return allocate(invoices, await _settled(uow, partner_id), as_of, await _credited(uow, partner_id))


def _summary(r: Any, a: Allocation) -> InvoiceSummary:
    return InvoiceSummary(
        id=r.id, invoice_number=r.invoice_number, partner_id=r.partner_id, partner_code=r.partner_code,
        partner_name=r.partner_name, period_from=r.period_from, period_to=r.period_to, issue_date=r.issue_date,
        due_date=r.due_date, currency=r.currency.strip(), charges=r.charges, credits=r.credits, total=r.total,
        line_count=r.line_count, credited=a.credited, paid=a.paid, outstanding=a.outstanding, status=a.status,  # type: ignore[arg-type]
        days_overdue=a.days_overdue)


async def oldest_overdue_days(uow: UnitOfWork, partner_id: UUID, as_of: date | None = None) -> int:
    """Days the oldest unpaid invoice is past its due date (0 when nothing is overdue)."""
    async with uow.system():
        invoices = await _invoices(uow, partner_id)
        if not invoices:
            return 0
        alloc, _ = await _allocate(uow, partner_id, invoices, as_of or today())
    return max((a.days_overdue for a in alloc.values()), default=0)


REMINDER_DAYS = (1, 7, 14, 30, 60)


@job("finance.overdue_reminders")
async def overdue_reminders() -> int:
    """Daily: email the partner's contact when an invoice becomes 1, 7, 14, 30 and 60 days overdue (once each)."""
    sent = 0
    async with runtime().db.unit_of_work(None) as uow:
        async with uow.system():
            accounts = (await uow.execute(
                """select c.partner_id, c.tenant_id, c.currency, c.overdue_grace_days,
                          pr.contact_email::text as contact_email
                   from public.b2b_credit_accounts c
                   join public.b2b_partner_profiles pr on pr.partner_id = c.partner_id""")).all()
        for acc in accounts:
            if not acc.contact_email:
                continue
            async with uow.system():
                invoices = await _invoices(uow, acc.partner_id)
                if not invoices:
                    continue
                alloc, _ = await _allocate(uow, acc.partner_id, invoices, today())
            for inv in invoices:
                a = alloc[inv.id]
                if a.days_overdue not in REMINDER_DAYS:
                    continue
                grace = acc.overdue_grace_days
                blocked = grace is not None and a.days_overdue > grace
                await queue_email(
                    uow, tenant_id=acc.tenant_id, template="invoice_overdue", recipient=acc.contact_email,
                    payload={"invoice_number": inv.invoice_number, "outstanding": f"{a.outstanding:.2f}",
                             "currency": acc.currency.strip(), "due_date": inv.due_date.isoformat(),
                             "days": str(a.days_overdue),
                             "consequence": "Booking on credit is paused until it is paid." if blocked else
                             (f"Booking on credit will pause if it is still unpaid {grace} days after the due date."
                              if grace is not None else "")},
                    dedupe_key=f"invoice-overdue:{inv.id}:{a.days_overdue}")
                sent += 1
    log.info("overdue_reminders", queued=sent)
    return sent


async def partner_invoices(uow: UnitOfWork, partner_id: UUID, as_of: date | None = None) -> list[InvoiceSummary]:
    as_of = as_of or today()
    async with uow.system():
        rows = await _invoices(uow, partner_id)
        alloc, _ = await _allocate(uow, partner_id, rows, as_of)
    return [_summary(r, alloc[r.id]) for r in reversed(rows)]


async def all_invoices(uow: UnitOfWork, *, partner_id: UUID | None, status: str | None,
                       date_from: date | None, date_to: date | None) -> list[InvoiceSummary]:
    as_of = today()
    async with uow.system():
        ids = [r.partner_id for r in await uow.execute(
            "select distinct partner_id from public.invoices where cast(:p as uuid) is null or partner_id = :p",
            {"p": partner_id})]
        out: list[InvoiceSummary] = []
        for pid in ids:
            rows = await _invoices(uow, pid)
            alloc, _ = await _allocate(uow, pid, rows, as_of)
            out += [_summary(r, alloc[r.id]) for r in rows]
    out = [i for i in out if (status is None or i.status == status)
           and (date_from is None or i.issue_date >= date_from) and (date_to is None or i.issue_date <= date_to)]
    return sorted(out, key=lambda i: (i.issue_date, i.invoice_number), reverse=True)


async def invoice_detail(uow: UnitOfWork, invoice_id: UUID, *, partner_id: UUID | None) -> InvoiceDetail:
    """partner_id: the caller's own partner (partner users); None for staff."""
    async with uow.system():
        head = (await uow.execute(INVOICE_SQL + " where i.id = :id", {"id": invoice_id})).first()
        if head is None or (partner_id is not None and head.partner_id != partner_id):
            raise NotFound("Invoice not found")
        summary = next(i for i in await partner_invoices(uow, head.partner_id) if i.id == invoice_id)
        lines = (await uow.execute(
            """select l.id, l.booking_id, b.reference as booking_reference, l.kind, l.description, l.occurred_at,
                      l.amount
               from public.invoice_lines l left join public.bookings b on b.id = l.booking_id
               where l.invoice_id = :id order by l.occurred_at, l.id""", {"id": invoice_id})).all()
        party = (await uow.execute(
            """select p.legal_name, pr.address, coalesce(c.payment_terms_days, 30) as terms
               from public.b2b_partners p join public.b2b_partner_profiles pr on pr.partner_id = p.id
               left join public.b2b_credit_accounts c on c.partner_id = p.id where p.id = :p""",
            {"p": head.partner_id})).one()
        notes = (await uow.execute(CREDIT_NOTE_SQL + " where c.invoice_id = :id order by c.created_at",
                                   {"id": invoice_id})).all()
    return InvoiceDetail(
        **summary.model_dump(), bill_to=party.legal_name, bill_to_address=dict(party.address or {}),
        payment_terms_days=party.terms,
        lines=[InvoiceLineOut(**ln._mapping, currency=summary.currency) for ln in lines],
        credit_notes=[_note(n) for n in notes])


CREDIT_NOTE_SQL = """
    select c.id, c.credit_note_number, c.invoice_id, i.invoice_number, c.currency, c.amount, c.reason,
           c.voids_invoice, coalesce(u.full_name, u.email::text) as created_by_name, c.created_at
    from public.credit_notes c join public.invoices i on i.id = c.invoice_id
    left join public.user_profiles u on u.id = c.created_by
"""


def _note(r: Any) -> CreditNoteOut:
    return CreditNoteOut(**{**r._mapping, "currency": r.currency.strip()})


async def issue_credit_note(uow: UnitOfWork, invoice_id: UUID, body: CreditNoteIn) -> InvoiceDetail:
    """Credit part of an invoice, or (no amount) void what is still outstanding on it. Finance only, audited;
    the partner is emailed. Never more than is outstanding on the invoice."""
    from app.modules.funds import accounts  # funds imports finance lazily too

    assert uow.principal is not None
    async with uow.system():
        head = (await uow.execute(INVOICE_SQL + " where i.id = :id", {"id": invoice_id})).first()
        if head is None:
            raise NotFound("Invoice not found")
        await uow.execute("select 1 from public.b2b_credit_accounts where partner_id = :p for update",
                          {"p": head.partner_id})
        alloc, _ = await _allocate(uow, head.partner_id, await _invoices(uow, head.partner_id), today())
        left = alloc[invoice_id].outstanding
        if left <= 0:
            raise Conflict("Nothing is outstanding on this invoice", extra={"code": "nothing_outstanding"})
        amount = body.amount if body.amount is not None else left
        if amount > left:
            raise Unprocessable(f"Only {left:.2f} {head.currency.strip()} is outstanding on this invoice",
                                extra={"code": "overcredit"})
        number = (await uow.execute("select 'CN-' || lpad(nextval('public.credit_note_number_seq')::text, 6, '0')"
                                    )).scalar_one()
        fid = await accounts.credit_note(uow, head.partner_id, amount, number=number, reason=body.reason)
        tenant_id = (await uow.execute("select tenant_id from public.invoices where id = :id",
                                       {"id": invoice_id})).scalar_one()
        await uow.execute(
            """insert into public.credit_notes (credit_note_number, tenant_id, partner_id, invoice_id, currency, amount,
                                                reason, voids_invoice, funds_transaction_id, created_by)
               values (:n, :t, :p, :i, :c, :a, :r, :v, :f, :by)""",
            {"n": number, "t": tenant_id, "p": head.partner_id, "i": invoice_id, "c": head.currency, "a": amount,
             "r": body.reason, "v": body.amount is None, "f": fid, "by": uow.principal.user_id})
        contact = (await uow.execute("select contact_email::text from public.b2b_partner_profiles "
                                     "where partner_id = :p", {"p": head.partner_id})).scalar_one_or_none()
    if contact:
        await queue_email(uow, tenant_id=tenant_id, template="credit_note_issued", recipient=contact, payload={
            "credit_note_number": number, "invoice_number": head.invoice_number, "amount": f"{amount:.2f}",
            "currency": head.currency.strip(), "reason": body.reason,
            "outstanding": f"{left - amount:.2f}"}, dedupe_key=f"credit-note:{number}")
    await audit.record(uow, action="invoice.voided" if body.amount is None else "invoice.credited",
                       resource_type="invoice", resource_id=invoice_id, tenant_id=tenant_id,
                       after={"credit_note": number, "amount": str(amount), "reason": body.reason})
    return await invoice_detail(uow, invoice_id, partner_id=None)


# -------------------------------------------------------------- billing run --
async def _descriptions(uow: UnitOfWork, booking_ids: list[UUID]) -> dict[UUID, str]:
    if not booking_ids:
        return {}
    rows = await uow.execute(
        """
        select b.id, b.reference, b.downstream_reference,
               (select string_agg(i.origin || '-' || i.destination, ' / ' order by i.sequence)
                  from public.booking_items i where i.booking_id = b.id) as route,
               (select min(i.departure_at) from public.booking_items i where i.booking_id = b.id) as departs,
               (select x.given_name || ' ' || x.family_name from public.booking_passengers x
                 where x.booking_id = b.id order by x.sequence limit 1) as lead,
               (select count(*) from public.booking_passengers x where x.booking_id = b.id) as pax,
               (select string_agg(cc.code || coalesce('/' || a.project_code, '') || ' '
                                  || trim(to_char(a.percent, 'FM990.##')) || '%', ', ' order by cc.code)
                  from public.corporate_cost_allocations a
                  join public.corporate_cost_centres cc on cc.id = a.cost_centre_id
                 where a.booking_id = b.id) as allocation
        from public.bookings b where b.id = any(:ids)
        """, {"ids": booking_ids})
    out = {}
    for r in rows:
        parts = [r.reference, r.route or "", f"departs {r.departs:%Y-%m-%d}" if r.departs else ""]
        who = r.lead + (f" +{r.pax - 1}" if r.pax > 1 else "") if r.lead else ""
        parts += [who, f"cost centre {r.allocation}" if r.allocation else "",
                  f"your ref {r.downstream_reference}" if r.downstream_reference else ""]
        out[r.id] = " · ".join(p for p in parts if p)
    return out


async def issue_for_partner(uow: UnitOfWork, account: Any, period_to: date,
                            created_by: UUID | None) -> UUID | None:
    """One invoice for everything unbilled up to period_to. Runs as the backend, in the caller's transaction."""
    await uow.execute("select 1 from public.b2b_credit_accounts where partner_id = :p for update",
                      {"p": account.partner_id})
    rows = (await uow.execute(UNBILLED_SQL, {"p": account.partner_id,
                                             "end": period_to + timedelta(days=1)})).all()
    if not rows:
        return None
    prev = (await uow.execute("select max(period_to) from public.invoices where partner_id = :p",
                              {"p": account.partner_id})).scalar_one()
    first = min(r.created_at for r in rows).date()
    period_from = min(first, prev + timedelta(days=1)) if prev else first
    charges = sum((r.amount for r in rows if r.kind == "capture"), ZERO)
    credits = sum((r.amount for r in rows if r.kind == "refund"), ZERO)
    issue = today()
    invoice_id: UUID = (await uow.execute(
        """insert into public.invoices (tenant_id, partner_id, period_from, period_to, issue_date, due_date, currency,
                                        charges, credits, total, line_count, created_by)
           values (:t, :p, :pf, :pt, :issue, :due, :cur, :ch, :cr, :tot, :n, :by) returning id""",
        {"t": account.tenant_id, "p": account.partner_id, "pf": period_from, "pt": period_to, "issue": issue,
         "due": issue + timedelta(days=account.payment_terms_days), "cur": account.currency, "ch": charges,
         "cr": credits, "tot": charges - credits, "n": len(rows), "by": created_by})).scalar_one()
    texts = await _descriptions(uow, [r.booking_id for r in rows if r.booking_id])
    for r in rows:
        refund = r.kind == "refund"
        text = texts.get(r.booking_id, "Credit account movement")
        await uow.execute(
            """insert into public.invoice_lines (invoice_id, funds_transaction_id, booking_id, kind, description,
                                                 amount, occurred_at)
               values (:i, :f, :b, :k, :d, :a, :at)""",
            {"i": invoice_id, "f": r.id, "b": r.booking_id, "k": "refund" if refund else "charge",
             "d": ("Refund: " + text) if refund else text, "a": -r.amount if refund else r.amount,
             "at": r.created_at})
    head = (await uow.execute(
        """select i.invoice_number, pr.contact_email::text as contact_email from public.invoices i
           join public.b2b_partner_profiles pr on pr.partner_id = i.partner_id where i.id = :i""",
        {"i": invoice_id})).one()
    number, contact = head.invoice_number, head.contact_email
    if contact:
        await queue_email(uow, tenant_id=account.tenant_id, template="invoice_issued", recipient=contact,
                          payload={"invoice_number": number, "total": f"{charges - credits:.2f}",
                                   "currency": account.currency.strip(),
                                   "due_date": (issue + timedelta(days=account.payment_terms_days)).isoformat(),
                                   "period": f"{period_from} to {period_to}"},
                          dedupe_key=f"invoice:{invoice_id}")
    await audit.record(uow, action="invoice.issued", resource_type="invoice", resource_id=invoice_id,
                       tenant_id=account.tenant_id,
                       after={"invoice_number": number, "partner_id": str(account.partner_id),
                              "total": str(charges - credits), "lines": len(rows), "period_to": str(period_to)})
    return invoice_id


async def billing_run(uow: UnitOfWork, period_to: date, partner_id: UUID | None,
                      created_by: UUID | None) -> list[UUID]:
    if period_to > today():
        raise Unprocessable("You can only bill up to today", extra={"code": "future_period"})
    async with uow.system():
        accounts = (await uow.execute(
            """select c.partner_id, c.tenant_id, c.currency, c.payment_terms_days from public.b2b_credit_accounts c
               where cast(:p as uuid) is null or c.partner_id = :p order by c.partner_id""",
            {"p": partner_id})).all()
        if partner_id is not None and not accounts:
            raise NotFound("This partner has no credit account")
        ids = []
        for a in accounts:
            invoice_id = await issue_for_partner(uow, a, period_to, created_by)
            if invoice_id:
                ids.append(invoice_id)
    return ids


@job("finance.monthly_invoices")
async def monthly_invoices() -> str:
    """Celery beat, 1st of each month: bill last month's credit activity for every partner."""
    end = today().replace(day=1) - timedelta(days=1)
    async with runtime().db.unit_of_work(None) as uow:
        ids = await billing_run(uow, end, None, None)
    log.info("monthly_invoices", period_to=str(end), invoices=len(ids))
    return f"{len(ids)} invoices"


# ------------------------------------------------------- ageing & statement --
async def ageing_row(uow: UnitOfWork, partner_id: UUID, as_of: date | None = None) -> AgeingRow:
    as_of = as_of or today()
    async with uow.system():
        p = (await uow.execute(
            """select p.id, p.partner_code, coalesce(p.trading_name, p.legal_name) as name, p.currency,
                      c.used, c.credit_limit
               from public.b2b_partners p left join public.b2b_credit_accounts c on c.partner_id = p.id
               where p.id = :p""", {"p": partner_id})).first()
        if p is None:
            raise NotFound("Partner not found")
        invoices = await _invoices(uow, partner_id)
        alloc, unapplied = await _allocate(uow, partner_id, invoices, as_of)
        unbilled_rows = (await uow.execute(UNBILLED_SQL, {"p": partner_id, "end": FAR_FUTURE})).all()
    buckets: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for a in alloc.values():
        if a.outstanding <= 0:
            continue
        d = a.days_overdue
        key = ("current" if d == 0 else "days_1_30" if d <= 30 else "days_31_60" if d <= 60
               else "days_61_90" if d <= 90 else "days_over_90")
        buckets[key] += a.outstanding
    outstanding = sum((a.outstanding for a in alloc.values()), ZERO)
    unbilled = sum((r.amount if r.kind == "capture" else -r.amount for r in unbilled_rows), ZERO)
    return AgeingRow(
        partner_id=p.id, partner_code=p.partner_code, partner_name=p.name, currency=p.currency.strip(),
        current=buckets["current"], days_1_30=buckets["days_1_30"], days_31_60=buckets["days_31_60"],
        days_61_90=buckets["days_61_90"], days_over_90=buckets["days_over_90"], outstanding=outstanding,
        unapplied=unapplied, unbilled=unbilled, credit_used=p.used if p.used is not None else ZERO,
        credit_limit=p.credit_limit if p.credit_limit is not None else ZERO,
        oldest_overdue_days=max((a.days_overdue for a in alloc.values()), default=0))


async def ageing_report(uow: UnitOfWork) -> list[AgeingRow]:
    async with uow.system():
        ids = [r[0] for r in await uow.execute(
            "select partner_id from public.b2b_credit_accounts order by partner_id")]
    rows = [await ageing_row(uow, pid) for pid in ids]
    return sorted(rows, key=lambda r: (-r.oldest_overdue_days, -r.outstanding, r.partner_name))


async def statement(uow: UnitOfWork, partner_id: UUID, date_from: date, date_to: date) -> AccountStatement:
    if date_from > date_to:
        raise Unprocessable("The period starts after it ends", extra={"code": "bad_range"})
    async with uow.system():
        name = (await uow.execute("select legal_name from public.b2b_partners where id = :p",
                                  {"p": partner_id})).scalar_one_or_none()
        if name is None:
            raise NotFound("Partner not found")
        invoices = await _invoices(uow, partner_id)
        settlements = (await uow.execute(
            """select created_at, amount, reference, note from public.b2b_funds_transactions
               where partner_id = :p and account = 'credit' and kind = 'settlement' order by created_at""",
            {"p": partner_id})).all()
        notes = (await uow.execute(CREDIT_NOTE_SQL + " where c.partner_id = :p order by c.created_at",
                                   {"p": partner_id})).all()
    ageing = await ageing_row(uow, partner_id)   # as of today
    opening = (sum((i.total for i in invoices if i.issue_date < date_from), ZERO)
               - sum((s.amount for s in settlements if s.created_at.date() < date_from), ZERO)
               - sum((n.amount for n in notes if n.created_at.date() < date_from), ZERO))
    events: list[tuple[date, int, StatementEntry]] = []
    cur = ageing.currency
    for i in invoices:
        if date_from <= i.issue_date <= date_to:
            events.append((i.issue_date, 0, StatementEntry(
                date=i.issue_date, kind="invoice", reference=i.invoice_number, invoice_id=i.id,
                description=f"Invoice for {i.period_from} to {i.period_to}, due {i.due_date}", currency=cur,
                debit=max(i.total, ZERO), credit=max(-i.total, ZERO), balance=ZERO)))
    for s in settlements:
        d = s.created_at.date()
        if date_from <= d <= date_to:
            events.append((d, 1, StatementEntry(
                date=d, kind="payment", reference=s.reference or "Payment", invoice_id=None,
                description="Payment received" + (f": {s.note}" if s.note else ""), currency=cur,
                debit=ZERO, credit=s.amount, balance=ZERO)))
    for n in notes:
        d = n.created_at.date()
        if date_from <= d <= date_to:
            events.append((d, 2, StatementEntry(
                date=d, kind="credit_note", reference=n.credit_note_number, invoice_id=n.invoice_id,
                description=f"Credit note on {n.invoice_number}: {n.reason}", currency=cur,
                debit=ZERO, credit=n.amount, balance=ZERO)))
    balance = opening
    entries = []
    for _, _, e in sorted(events, key=lambda x: (x[0], x[1])):
        balance += e.debit - e.credit
        entries.append(e.model_copy(update={"balance": balance}))
    return AccountStatement(partner_id=partner_id, partner_name=name, date_from=date_from, date_to=date_to,
                            currency=cur, opening_balance=opening, entries=entries, closing_balance=balance,
                            ageing=ageing)


# -------------------------------------------------------------------- PDF --
def invoice_pdf(inv: InvoiceDetail, issuer: str) -> bytes:
    """The invoice as a PDF: header, bill-to, lines, totals, credit notes and payment status."""
    from app.core.pdf import MARGIN, Document

    cur = inv.currency
    money = lambda v: f"{v:,.2f} {cur}"   # noqa: E731
    doc = Document(f"{issuer} invoice {inv.invoice_number}")
    doc.text(MARGIN, issuer, size=16, bold=True)
    doc.text(380, "INVOICE", size=16, bold=True)
    doc.line(16, 10)
    addr = inv.bill_to_address
    left = [inv.bill_to, *(v for k in ("line1", "line2", "city", "postcode", "country") if (v := addr.get(k)))]
    right = [f"Number: {inv.invoice_number}", f"Issued: {inv.issue_date}", f"Due: {inv.due_date}",
             f"Period: {inv.period_from} to {inv.period_to}", f"Terms: {inv.payment_terms_days} days"]
    doc.text(MARGIN, "Bill to", size=9, bold=True)
    doc.line(9)
    for i in range(max(len(left), len(right))):
        if i < len(left):
            doc.text(MARGIN, left[i], width=300)
        if i < len(right):
            doc.text(380, right[i])
        doc.line()
    doc.line(4)
    cols = [(MARGIN, 80, "Date", "left"), (130, 300, "Description", "left"), (435, 110, f"Amount ({cur})", "right")]
    doc.row(cols, bold=True)
    doc.rule()
    for ln in inv.lines:
        doc.row([(MARGIN, 80, f"{ln.occurred_at:%Y-%m-%d}", "left"), (130, 300, ln.description, "left"),
                 (435, 110, f"{ln.amount:,.2f}", "right")])
    doc.rule()
    totals = [("Charges", inv.charges), ("Refunds", -inv.credits), ("Invoice total", inv.total)]
    if inv.credited:
        totals.append(("Credit notes", -inv.credited))
    totals += [("Paid", -inv.paid), ("Outstanding", inv.outstanding)]
    for label, value in totals:
        doc.row([(300, 130, label, "left"), (435, 110, money(value), "right")],
                bold=label in ("Invoice total", "Outstanding"))
    if inv.credit_notes:
        doc.line(6)
        doc.text(MARGIN, "Credit notes", size=10, bold=True)
        doc.line()
        for n in inv.credit_notes:
            doc.row([(MARGIN, 80, n.credit_note_number, "left"),
                     (130, 300, f"{n.created_at:%Y-%m-%d} - {n.reason}", "left"),
                     (435, 110, f"-{n.amount:,.2f}", "right")])
    doc.line(10)
    status = {"paid": "Paid in full. Thank you.", "credited": "Cancelled by credit note; nothing to pay.",
              "overdue": f"Overdue by {inv.days_overdue} days. Please pay {money(inv.outstanding)} now."}
    doc.text(MARGIN, status.get(inv.status, f"Please pay {money(inv.outstanding)} by {inv.due_date}, quoting "
                                            f"{inv.invoice_number}."), size=10, bold=True)
    return doc.render()
