"""Funds read models. Partner callers are limited to their own partner by the router; staff by permission."""

from datetime import datetime
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.money import ZERO
from app.modules.funds.earnings import payable
from app.modules.funds.schemas import (
    CreditOut,
    EarningOut,
    EarningsStatement,
    FundsSummary,
    FundsTransactionOut,
    ReconciliationRunOut,
    WalletOut,
)


async def summary(uow: UnitOfWork, partner_id: UUID, *, wallet: bool, credit: bool) -> FundsSummary:
    async with uow.system():
        p = (await uow.execute(
            """select p.id, p.currency, s.payment_methods,
                      w.balance, w.held, c.credit_limit, c.used, c.held as credit_held, c.status, c.payment_terms_days,
                      c.overdue_grace_days
               from public.b2b_partners p
               join public.b2b_partner_settings s on s.partner_id = p.id
               left join public.b2b_wallets w on w.partner_id = p.id
               left join public.b2b_credit_accounts c on c.partner_id = p.id
               where p.id = :p""", {"p": partner_id})).one()
    cur = p.currency.strip()
    w = WalletOut(currency=cur, balance=p.balance or ZERO, held=p.held or ZERO,
                  available=(p.balance or ZERO) - (p.held or ZERO)) if wallet else None
    c = None
    if credit and p.credit_limit is not None:
        from app.modules.finance.invoicing import oldest_overdue_days  # finance builds on funds

        overdue = await oldest_overdue_days(uow, partner_id)
        c = CreditOut(currency=cur, credit_limit=p.credit_limit, used=p.used, held=p.credit_held,
                      available=max(p.credit_limit - p.used - p.credit_held, ZERO), status=p.status,
                      payment_terms_days=p.payment_terms_days, overdue_grace_days=p.overdue_grace_days,
                      oldest_overdue_days=overdue,
                      paused_for_overdue=p.overdue_grace_days is not None and overdue > p.overdue_grace_days)
    return FundsSummary(partner_id=p.id, currency=cur, payment_methods=list(p.payment_methods), wallet=w, credit=c,
                        earnings_payable=await payable(uow, partner_id) if wallet else None)


async def transactions(uow: UnitOfWork, partner_id: UUID, *, accounts: list[str], before: datetime | None,
                       limit: int) -> list[FundsTransactionOut]:
    if not accounts:
        return []
    async with uow.system():
        rows = (await uow.execute(
            """select f.id, f.account, f.kind::text as kind, f.amount, f.currency, f.balance_after, f.held_after,
                      f.booking_id, b.reference as booking_reference, f.reference, f.note, f.created_at,
                      coalesce(u.full_name, u.email::text) as created_by_name
               from public.b2b_funds_transactions f
               left join public.bookings b on b.id = f.booking_id
               left join public.user_profiles u on u.id = f.created_by
               where f.partner_id = :p and f.account = any(:acc)
                 and (cast(:before as timestamptz) is null or f.created_at < :before)
               order by f.created_at desc, f.id limit :n""",
            {"p": partner_id, "acc": accounts, "before": before, "n": limit})).all()
    return [FundsTransactionOut(**r._mapping) for r in rows]


async def statement(uow: UnitOfWork, partner_id: UUID, *, since: datetime | None, limit: int) -> EarningsStatement:
    async with uow.system():
        cur = (await uow.execute("select currency from public.b2b_partners where id = :p",
                                 {"p": partner_id})).scalar_one().strip()
        rows = (await uow.execute(
            """select e.id, e.booking_id, b.reference as booking_reference, e.kind, e.currency, e.amount, e.status,
                      e.earned_at, e.paid_at, e.reversed_at, e.reversed_amount
               from public.b2b_earnings e join public.bookings b on b.id = e.booking_id
               where e.partner_id = :p and (cast(:since as timestamptz) is null or e.earned_at >= :since)
               order by e.earned_at desc limit :n""", {"p": partner_id, "since": since, "n": limit})).all()
        totals = (await uow.execute(
            """select coalesce(sum(amount) filter (where kind = 'commission'), 0) as commission_earned,
                      coalesce(sum(amount) filter (where kind = 'agency_markup'), 0) as markup_earned,
                      coalesce(sum(amount) filter (where kind = 'reseller_markup'), 0) as reseller_markup_earned,
                      coalesce(sum(case when reversed_at is not null and reversed_at <= paid_at
                                        then amount - reversed_amount else amount end)
                               filter (where paid_at is not null), 0) as paid_out,
                      coalesce(sum(reversed_amount), 0) as reversed
               from public.b2b_earnings
               where partner_id = :p and (cast(:since as timestamptz) is null or earned_at >= :since)""",
            {"p": partner_id, "since": since})).one()
    return EarningsStatement(currency=cur, payable=await payable(uow, partner_id), **totals._mapping,
                             items=[EarningOut(**r._mapping) for r in rows])


async def runs(uow: UnitOfWork, limit: int = 30) -> list[ReconciliationRunOut]:
    async with uow.system():
        rows = (await uow.execute(
            """select r.id, r.started_at, r.finished_at, r.status, r.checks, r.mismatches,
                      coalesce(u.full_name, u.email::text) as triggered_by_name
               from public.ledger_reconciliation_runs r left join public.user_profiles u on u.id = r.triggered_by
               order by r.started_at desc limit :n""", {"n": limit})).all()
    return [ReconciliationRunOut(**r._mapping) for r in rows]
