"""Ledger reconciliation (blueprint §10, §15): the ledger is the source of truth.

Checks, per partner:
  wallet.balance == funds in partner_wallet + partner_wallet_held
  wallet.held    == partner_wallet_held == open wallet payment holds
  credit.used    == partner_receivable
  credit.held    == partner_credit_held == open credit payment holds
  earnings owed  == partner_earnings_payable
and globally: every currency's entries sum to zero (trial balance).
"""

import json
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.jobs import job
from app.core.logging import get_logger
from app.core.money import ZERO
from app.core.runtime import runtime
from app.modules.funds.earnings import payable
from app.modules.ledger.service import balance
from app.modules.notifications.service import queue_email

log = get_logger(__name__)
PLATFORM_TENANT = UUID("00000000-0000-0000-0000-000000000001")


async def _open_holds(uow: UnitOfWork, partner_id: UUID, method: str) -> Decimal:
    return (await uow.execute(
        """select coalesce(sum(p.amount), 0) from public.payments p join public.bookings b on b.id = p.booking_id
           where b.partner_id = :p and p.method = cast(:m as public.payment_source) and p.status = 'authorised'""",
        {"p": partner_id, "m": method})).scalar_one()


async def run_checks(uow: UnitOfWork) -> tuple[int, list[dict[str, Any]]]:
    checks, problems = 0, []

    def expect(what: str, partner_id: UUID | None, projection: Decimal, ledger: Decimal) -> None:
        nonlocal checks
        checks += 1
        if projection != ledger:
            problems.append({"check": what, "partner_id": str(partner_id) if partner_id else None,
                             "expected": str(ledger), "found": str(projection),
                             "difference": str(projection - ledger)})

    async with uow.system():
        partners = (await uow.execute(
            """select p.id, p.tenant_id, p.currency, w.balance, w.held, c.used, c.held as credit_held
               from public.b2b_partners p
               left join public.b2b_wallets w on w.partner_id = p.id
               left join public.b2b_credit_accounts c on c.partner_id = p.id""")).all()
        for p in partners:
            t, cur = p.tenant_id, p.currency.strip()
            wallet = -await balance(uow, t, "partner_wallet", cur, p.id)
            wallet_held = -await balance(uow, t, "partner_wallet_held", cur, p.id)
            expect("wallet balance", p.id, p.balance or ZERO, wallet + wallet_held)
            expect("wallet held", p.id, p.held or ZERO, wallet_held)
            expect("wallet holds vs payments", p.id, p.held or ZERO, await _open_holds(uow, p.id, "wallet"))
            expect("credit used", p.id, p.used or ZERO, await balance(uow, t, "partner_receivable", cur, p.id))
            credit_held = await balance(uow, t, "partner_credit_held", cur, p.id)
            expect("credit held", p.id, p.credit_held or ZERO, credit_held)
            expect("credit holds vs payments", p.id, p.credit_held or ZERO, await _open_holds(uow, p.id, "credit"))
            expect("earnings payable", p.id, await payable(uow, p.id),
                   -await balance(uow, t, "partner_earnings_payable", cur, p.id))
        # White-label subscription bills: each brand's receivable equals its open bills (Phase 8).
        owed = (await uow.execute(
            """select x.tenant_id, x.currency, coalesce(sum(b.total), 0) as open_total
               from (select owner_id as tenant_id, currency from public.ledger_accounts
                      where code = 'tenant_receivable' and owner_type = 'tenant'
                     union select tenant_id, currency from public.tenant_bills where status = 'open') x
               left join public.tenant_bills b on b.tenant_id = x.tenant_id and b.currency = x.currency
                                              and b.status = 'open'
               group by x.tenant_id, x.currency""")).all()
        for o in owed:
            expect("brand subscription receivable", o.tenant_id, o.open_total,
                   await balance(uow, PLATFORM_TENANT, "tenant_receivable", o.currency.strip(), o.tenant_id))
        # White-label agency earnings: what each agency is owed equals its unpaid earning lines (Agency CRM B).
        agency = (await uow.execute(
            """select x.tenant_id, x.currency, coalesce(sum(e.amount), 0) as unpaid
               from (select owner_id as tenant_id, currency from public.ledger_accounts
                      where code = 'agency_earnings_payable' and owner_type = 'tenant'
                     union select tenant_id, currency from public.tenant_earnings where payout_id is null) x
               left join public.tenant_earnings e on e.tenant_id = x.tenant_id and e.currency = x.currency
                                                 and e.payout_id is null
               group by x.tenant_id, x.currency""")).all()
        for a in agency:
            expect("agency earnings payable", a.tenant_id, a.unpaid,
                   -await balance(uow, a.tenant_id, "agency_earnings_payable", a.currency.strip(), a.tenant_id))
        # API usage bills: each API client's receivable equals its open bills (Phase 9).
        api_owed = (await uow.execute(
            """select x.client_id, x.currency, coalesce(sum(b.total), 0) as open_total
               from (select owner_id as client_id, currency from public.ledger_accounts
                      where code = 'api_receivable' and owner_type = 'api_client'
                     union select api_client_id, currency from public.api_bills where status = 'open') x
               left join public.api_bills b on b.api_client_id = x.client_id and b.currency = x.currency
                                           and b.status = 'open'
               group by x.client_id, x.currency""")).all()
        for o in api_owed:
            expect("API usage receivable", o.client_id, o.open_total,
                   await balance(uow, PLATFORM_TENANT, "api_receivable", o.currency.strip(), o.client_id))
        trial = (await uow.execute(
            "select currency, sum(amount) as total from public.ledger_entries group by currency")).all()
        for row in trial:
            expect(f"trial balance {row.currency}", None, row.total, ZERO)
    return checks, problems


async def reconcile(uow: UnitOfWork, triggered_by: UUID | None = None) -> UUID:
    async with uow.system():
        run_id = (await uow.execute(
            "insert into public.ledger_reconciliation_runs (triggered_by) values (:by) returning id",
            {"by": triggered_by})).scalar_one()
        checks, problems = await run_checks(uow)
        await uow.execute(
            """update public.ledger_reconciliation_runs set finished_at = now(), checks = :n,
                 status = :s, mismatches = cast(:m as jsonb) where id = :id""",
            {"id": run_id, "n": checks, "s": "mismatch" if problems else "ok", "m": json.dumps(problems)})
    if problems:
        log.error("ledger reconciliation mismatch", run_id=str(run_id), mismatches=problems)
        await _alert(uow, run_id, problems)
    return run_id


async def _alert(uow: UnitOfWork, run_id: UUID, problems: list[dict[str, Any]]) -> None:
    """Email every active staff member who can reconcile (until paging/monitoring is chosen)."""
    async with uow.system():
        recipients = (await uow.execute(
            """select u.email::text from public.user_profiles u
               where u.actor_type = 'platform_staff' and u.status = 'active' and u.email is not null
                 and app.has_permission_for(u.id, 'finance.reconcile') order by 1""")).scalars().all()
    lines = "\n".join(f"- {json.dumps(p, default=str)}" for p in problems[:20])
    more = f"\n... and {len(problems) - 20} more" if len(problems) > 20 else ""
    for email in recipients:
        await queue_email(uow, tenant_id=PLATFORM_TENANT, template="reconciliation_mismatch", recipient=email,
                          payload={"run_id": str(run_id), "count": str(len(problems)), "details": lines + more},
                          dedupe_key=f"recon-alert:{run_id}:{email}")


@job("finance.reconcile")
async def reconcile_job() -> str:
    async with runtime().db.unit_of_work(None) as uow:
        return str(await reconcile(uow))
