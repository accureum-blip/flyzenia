"""Wallet top-ups by bank transfer (Phase 4 gap: "card only; bank transfers recorded as adjustments").

The partner notifies a transfer (amount + bank reference). Finance confirms it once the money has arrived,
entering the amount actually received; that credits the wallet with a ledger posting bank_clearing ->
partner_wallet. Or finance rejects it with a reason. Both outcomes are emailed to the partner's contact.
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.core import audit
from app.core.auth import CurrentPrincipal
from app.core.db import UnitOfWork, Uow
from app.core.errors import Conflict, NotFound
from app.core.permissions import require_permission
from app.modules.agency.access import require_agent
from app.modules.funds import accounts
from app.modules.funds.accounts import partner_ref
from app.modules.notifications.service import queue_email

partner_router = APIRouter(prefix="/v1/partner/wallet/bank-transfers", tags=["partner-funds"])
admin_router = APIRouter(prefix="/v1/admin/finance/bank-transfers", tags=["partner-funds"])
Status = Literal["pending", "credited", "rejected"]


class BankTransferCreate(BaseModel):
    amount: Decimal = Field(gt=0, le=Decimal("1000000"), decimal_places=2)
    reference: str = Field(min_length=3, max_length=100, description="The reference on your bank transfer")
    note: str | None = Field(None, max_length=500)


class BankTransferConfirm(BaseModel):
    amount_received: Decimal = Field(gt=0, le=Decimal("1000000"), decimal_places=2,
                                     description="What actually arrived; this is what the wallet is credited")
    note: str | None = Field(None, max_length=500)


class BankTransferReject(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


class BankTransferOut(BaseModel):
    id: UUID
    partner_id: UUID
    partner_code: str
    partner_name: str
    currency: str
    amount: Decimal
    reference: str
    note: str | None
    status: Status
    amount_received: Decimal | None
    decision_note: str | None
    requested_by_name: str | None
    decided_by_name: str | None
    created_at: datetime
    decided_at: datetime | None


_SQL = """
    select t.id, t.partner_id, p.partner_code, coalesce(p.trading_name, p.legal_name) as partner_name,
           trim(t.currency) as currency, t.amount, t.reference, t.note, t.status, t.amount_received, t.decision_note,
           coalesce(rq.full_name, rq.email::text) as requested_by_name,
           coalesce(dc.full_name, dc.email::text) as decided_by_name, t.created_at, t.decided_at
    from public.b2b_bank_transfers t join public.b2b_partners p on p.id = t.partner_id
    left join public.user_profiles rq on rq.id = t.requested_by
    left join public.user_profiles dc on dc.id = t.decided_by
"""


async def _one(uow: UnitOfWork, transfer_id: UUID, *, lock: bool = False) -> BankTransferOut:
    async with uow.system():
        if lock:
            await uow.execute("select 1 from public.b2b_bank_transfers where id = :id for update", {"id": transfer_id})
        row = (await uow.execute(_SQL + " where t.id = :id", {"id": transfer_id})).first()
    if row is None:
        raise NotFound("Bank transfer not found")
    return BankTransferOut(**row._mapping)


async def _notify(uow: UnitOfWork, t: BankTransferOut, tenant_id: UUID, template: str, **extra: str) -> None:
    async with uow.system():
        contact = (await uow.execute(
            "select contact_email::text from public.b2b_partner_profiles where partner_id = :p",
            {"p": t.partner_id})).scalar()
    if contact:
        await queue_email(uow, tenant_id=tenant_id, template=template, recipient=contact,
                          payload={"reference": t.reference, "currency": t.currency, "amount": f"{t.amount:.2f}",
                                   **extra},
                          dedupe_key=f"{template}:{t.id}")


# ------------------------------------------------------------------ partner --
@partner_router.get("", response_model=list[BankTransferOut], summary="My bank-transfer top-ups, newest first")
async def my_transfers(principal: CurrentPrincipal, uow: Uow) -> list[BankTransferOut]:
    agent = await require_agent(uow, "wallet.read")
    async with uow.system():
        rows = (await uow.execute(_SQL + " where t.partner_id = :p order by t.created_at desc limit 50",
                                  {"p": agent.partner_id})).all()
    return [BankTransferOut(**r._mapping) for r in rows]


@partner_router.post("", status_code=201, response_model=BankTransferOut,
                     summary="Tell us about a bank transfer to top up the wallet")
async def notify_transfer(body: BankTransferCreate, principal: CurrentPrincipal, uow: Uow) -> BankTransferOut:
    agent = await require_agent(uow, "wallet.topup")
    await require_permission(uow, "wallet.topup", "partner", agent.partner_id)
    ref = await partner_ref(uow, agent.partner_id)
    async with uow.system():
        pending = (await uow.execute(
            "select count(*) from public.b2b_bank_transfers where partner_id = :p and status = 'pending'",
            {"p": agent.partner_id})).scalar_one()
        if pending >= 10:
            raise Conflict("You have 10 transfers waiting to be confirmed; please wait for those first")
        tid = (await uow.execute(
            """insert into public.b2b_bank_transfers (partner_id, tenant_id, currency, amount, reference, note,
                                                      requested_by)
               values (:p, :t, :c, :a, :r, :n, :by) returning id""",
            {"p": agent.partner_id, "t": ref.tenant_id, "c": ref.currency, "a": body.amount,
             "r": body.reference.strip(), "n": body.note, "by": principal.user_id})).scalar_one()
    await audit.record(uow, action="wallet.bank_transfer_notified", resource_type="partner",
                       resource_id=agent.partner_id, tenant_id=ref.tenant_id,
                       metadata={"transfer_id": str(tid), "amount": str(body.amount), "reference": body.reference})
    return await _one(uow, tid)


# -------------------------------------------------------------------- staff --
@admin_router.get("", response_model=list[BankTransferOut], summary="Bank-transfer top-ups (finance)")
async def list_transfers(principal: CurrentPrincipal, uow: Uow, status: Status | None = "pending",
                         limit: int = Query(100, ge=1, le=500)) -> list[BankTransferOut]:
    await require_permission(uow, "wallet.manage")
    async with uow.system():
        rows = (await uow.execute(
            _SQL + " where (cast(:s as text) is null or t.status = cast(:s as text)) order by t.created_at limit :l",
            {"s": status, "l": limit})).all()
    return [BankTransferOut(**r._mapping) for r in rows]


@admin_router.post("/{transfer_id}/confirm", response_model=BankTransferOut,
                   summary="Money arrived: credit the wallet with the amount received")
async def confirm_transfer(transfer_id: UUID, body: BankTransferConfirm, principal: CurrentPrincipal,
                           uow: Uow) -> BankTransferOut:
    await require_permission(uow, "wallet.manage")
    t = await _one(uow, transfer_id, lock=True)
    if t.status != "pending":
        raise Conflict(f"This transfer is already {t.status}")
    ref = await partner_ref(uow, t.partner_id)
    amount = body.amount_received
    fid = await accounts.bank_top_up(uow, t.partner_id, amount, transfer_id=t.id, reference=t.reference,
                                     note=body.note)
    async with uow.system():
        await uow.execute(
            """update public.b2b_bank_transfers set status = 'credited', amount_received = :a, decision_note = :n,
                      decided_by = :by, decided_at = now(), funds_transaction_id = :f where id = :id""",
            {"a": amount, "n": body.note, "by": principal.user_id, "f": fid, "id": t.id})
    await audit.record(uow, action="wallet.bank_transfer_credited", resource_type="partner", resource_id=t.partner_id,
                       tenant_id=ref.tenant_id,
                       metadata={"transfer_id": str(t.id), "notified": str(t.amount), "received": str(amount),
                                 "reference": t.reference})
    await _notify(uow, t, ref.tenant_id, "bank_transfer_credited", received=f"{amount:.2f}")
    return await _one(uow, t.id)


@admin_router.post("/{transfer_id}/reject", response_model=BankTransferOut,
                   summary="The money did not arrive (or cannot be matched)")
async def reject_transfer(transfer_id: UUID, body: BankTransferReject, principal: CurrentPrincipal,
                          uow: Uow) -> BankTransferOut:
    await require_permission(uow, "wallet.manage")
    t = await _one(uow, transfer_id, lock=True)
    if t.status != "pending":
        raise Conflict(f"This transfer is already {t.status}")
    ref = await partner_ref(uow, t.partner_id)
    async with uow.system():
        await uow.execute(
            """update public.b2b_bank_transfers set status = 'rejected', decision_note = :n, decided_by = :by,
                      decided_at = now() where id = :id""", {"n": body.reason, "by": principal.user_id, "id": t.id})
    await audit.record(uow, action="wallet.bank_transfer_rejected", resource_type="partner", resource_id=t.partner_id,
                       tenant_id=ref.tenant_id, metadata={"transfer_id": str(t.id), "reason": body.reason})
    await _notify(uow, t, ref.tenant_id, "bank_transfer_rejected", reason=body.reason)
    return await _one(uow, t.id)
