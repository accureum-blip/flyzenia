"""Partner funds API: wallet, credit, earnings (partner users and finance staff) and reconciliation."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse

from app.core.auth import CurrentPrincipal
from app.core.db import UnitOfWork, Uow
from app.core.errors import Forbidden
from app.core.idempotency import run_idempotent
from app.core.permissions import require_permission
from app.modules.agency.access import holds_anywhere_in_partner, load_agent, require_agent
from app.modules.funds import accounts, earnings, queries, reconcile
from app.modules.funds.schemas import (
    CreditUpdate,
    EarningsStatement,
    FundsMovementOut,
    FundsSummary,
    FundsTransactionOut,
    PayoutOut,
    ReconciliationRunOut,
    SettlementCreate,
    TopUpCreate,
    WalletAdjustment,
)

partner_router = APIRouter(prefix="/v1/partner", tags=["partner-funds"])
admin_router = APIRouter(prefix="/v1/admin", tags=["partner-funds"])
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=255)]
Account = Literal["wallet", "credit"]


async def _partner_visibility(uow: UnitOfWork) -> tuple[UUID, bool, bool]:
    agent = await load_agent(uow)
    wallet = await holds_anywhere_in_partner(uow, agent, "wallet.read")
    credit = await holds_anywhere_in_partner(uow, agent, "credit.read")
    if not (wallet or credit):
        raise Forbidden("Missing permission 'wallet.read' or 'credit.read'")
    return agent.partner_id, wallet, credit


async def _staff_visibility(uow: UnitOfWork) -> tuple[bool, bool]:
    wallet, credit = await uow.has_permission("wallet.read"), await uow.has_permission("credit.read")
    if not (wallet or credit):
        await require_permission(uow, "wallet.read")
    return wallet, credit


# ------------------------------------------------------------------ partner side --
@partner_router.get("/funds", response_model=FundsSummary, summary="Wallet, credit and earnings owed")
async def my_funds(principal: CurrentPrincipal, uow: Uow) -> FundsSummary:
    pid, wallet, credit = await _partner_visibility(uow)
    return await queries.summary(uow, pid, wallet=wallet, credit=credit)


@partner_router.get("/funds/transactions", response_model=list[FundsTransactionOut],
                    summary="Wallet and credit movements, newest first")
async def my_transactions(principal: CurrentPrincipal, uow: Uow, account: Account | None = None,
                          before: datetime | None = None,
                          limit: int = Query(100, ge=1, le=500)) -> list[FundsTransactionOut]:
    pid, wallet, credit = await _partner_visibility(uow)
    allowed = [a for a, ok in (("wallet", wallet), ("credit", credit)) if ok and account in (None, a)]
    return await queries.transactions(uow, pid, accounts=allowed, before=before, limit=limit)


@partner_router.post("/wallet/top-ups", status_code=201, response_model=FundsMovementOut,
                     summary="Add funds to the wallet by card (idempotent)")
async def top_up(body: TopUpCreate, request: Request, principal: CurrentPrincipal, uow: Uow,
                 idempotency_key: IdempotencyKey) -> JSONResponse:
    agent = await require_agent(uow, "wallet.topup")
    await require_permission(uow, "wallet.topup", "partner", agent.partner_id)

    async def handler() -> tuple[int, FundsMovementOut]:
        fid = await accounts.top_up(uow, agent.partner_id, body.amount, body.payment_token, idempotency_key)
        return 201, FundsMovementOut(funds_transaction_id=fid, summary=await queries.summary(
            uow, agent.partner_id, wallet=True, credit=await uow.has_permission("credit.read", "partner",
                                                                                agent.partner_id)))

    return await run_idempotent(uow, request, scope="POST /v1/partner/wallet/top-ups", payload=body,
                                handler=handler)


@partner_router.get("/earnings", response_model=EarningsStatement, summary="Commission and markup statement")
async def my_earnings(principal: CurrentPrincipal, uow: Uow, since: datetime | None = None,
                      limit: int = Query(200, ge=1, le=1000)) -> EarningsStatement:
    agent = await load_agent(uow)
    if not (await holds_anywhere_in_partner(uow, agent, "wallet.read")
            or await holds_anywhere_in_partner(uow, agent, "pricing.read")):
        raise Forbidden("Missing permission 'wallet.read'")
    return await queries.statement(uow, agent.partner_id, since=since, limit=limit)


# -------------------------------------------------------------------- staff side --
@admin_router.get("/partners/{partner_id}/funds", response_model=FundsSummary, summary="A partner's funds")
async def partner_funds(partner_id: UUID, principal: CurrentPrincipal, uow: Uow) -> FundsSummary:
    wallet, credit = await _staff_visibility(uow)
    return await queries.summary(uow, partner_id, wallet=wallet, credit=credit)


@admin_router.get("/partners/{partner_id}/funds/transactions", response_model=list[FundsTransactionOut],
                  summary="A partner's wallet and credit movements")
async def partner_transactions(partner_id: UUID, principal: CurrentPrincipal, uow: Uow,
                               account: Account | None = None, before: datetime | None = None,
                               limit: int = Query(100, ge=1, le=500)) -> list[FundsTransactionOut]:
    wallet, credit = await _staff_visibility(uow)
    allowed = [a for a, ok in (("wallet", wallet), ("credit", credit)) if ok and account in (None, a)]
    return await queries.transactions(uow, partner_id, accounts=allowed, before=before, limit=limit)


@admin_router.get("/partners/{partner_id}/earnings", response_model=EarningsStatement,
                  summary="A partner's commission and markup statement")
async def partner_earnings(partner_id: UUID, principal: CurrentPrincipal, uow: Uow, since: datetime | None = None,
                           limit: int = Query(200, ge=1, le=1000)) -> EarningsStatement:
    await require_permission(uow, "wallet.read")
    return await queries.statement(uow, partner_id, since=since, limit=limit)


@admin_router.post("/partners/{partner_id}/wallet/adjustments", status_code=201, response_model=FundsMovementOut,
                   summary="Credit or debit a partner wallet (finance; audited; idempotent)")
async def adjust_wallet(partner_id: UUID, body: WalletAdjustment, request: Request, principal: CurrentPrincipal,
                        uow: Uow, idempotency_key: IdempotencyKey) -> JSONResponse:
    await require_permission(uow, "wallet.manage")

    async def handler() -> tuple[int, FundsMovementOut]:
        fid = await accounts.adjust(uow, partner_id, body.amount, body.reason)
        return 201, FundsMovementOut(funds_transaction_id=fid,
                                     summary=await queries.summary(uow, partner_id, wallet=True, credit=True))

    return await run_idempotent(uow, request, scope=f"POST /v1/admin/partners/{partner_id}/wallet/adjustments",
                                payload=body, handler=handler)


@admin_router.put("/partners/{partner_id}/credit", response_model=FundsSummary,
                  summary="Set the credit limit, status and payment terms (finance; audited)")
async def update_credit(partner_id: UUID, body: CreditUpdate, principal: CurrentPrincipal, uow: Uow) -> FundsSummary:
    await require_permission(uow, "credit.manage")
    await accounts.set_credit(uow, partner_id, credit_limit=body.credit_limit, status=body.status,
                              payment_terms_days=body.payment_terms_days,
                              overdue_grace_days=body.overdue_grace_days)
    return await queries.summary(uow, partner_id, wallet=True, credit=True)


@admin_router.post("/partners/{partner_id}/credit/settlements", status_code=201, response_model=FundsMovementOut,
                   summary="Record a payment from the partner against credit used (idempotent)")
async def settle_credit(partner_id: UUID, body: SettlementCreate, request: Request, principal: CurrentPrincipal,
                        uow: Uow, idempotency_key: IdempotencyKey) -> JSONResponse:
    await require_permission(uow, "credit.manage")

    async def handler() -> tuple[int, FundsMovementOut]:
        fid = await accounts.settle(uow, partner_id, body.amount, body.reference, body.note)
        return 201, FundsMovementOut(funds_transaction_id=fid,
                                     summary=await queries.summary(uow, partner_id, wallet=True, credit=True))

    return await run_idempotent(uow, request, scope=f"POST /v1/admin/partners/{partner_id}/credit/settlements",
                                payload=body, handler=handler)


@admin_router.post("/partners/{partner_id}/earnings/payouts", status_code=201, response_model=PayoutOut,
                   summary="Pay commission and markup owed into the partner's wallet (idempotent)")
async def pay_out(partner_id: UUID, request: Request, principal: CurrentPrincipal, uow: Uow,
                  idempotency_key: IdempotencyKey) -> JSONResponse:
    await require_permission(uow, "wallet.manage")

    async def handler() -> tuple[int, PayoutOut]:
        fid, amount = await earnings.payout(uow, partner_id)
        return 201, PayoutOut(funds_transaction_id=fid, amount=amount,
                              summary=await queries.summary(uow, partner_id, wallet=True, credit=True))

    return await run_idempotent(uow, request, scope=f"POST /v1/admin/partners/{partner_id}/earnings/payouts",
                                payload={}, handler=handler)


@admin_router.get("/reconciliation/runs", response_model=list[ReconciliationRunOut],
                  summary="Recent ledger reconciliation runs")
async def reconciliation_runs(principal: CurrentPrincipal, uow: Uow) -> list[ReconciliationRunOut]:
    await require_permission(uow, "finance.reconcile")
    return await queries.runs(uow)


@admin_router.post("/reconciliation/runs", status_code=201, response_model=ReconciliationRunOut,
                   summary="Reconcile wallets, credit and earnings against the ledger now")
async def run_reconciliation(principal: CurrentPrincipal, uow: Uow) -> ReconciliationRunOut:
    await require_permission(uow, "finance.reconcile")
    run_id = await reconcile.reconcile(uow, principal.user_id)
    return next(r for r in await queries.runs(uow) if r.id == run_id)
