"""Approval delegation (Phase 5 gap): an approver hands their approvals to a colleague for a period.

While a delegation is active the delegate can decide requests addressed to the delegator, sees them in their
inbox and is emailed about new requests and reminders. Anyone can delegate their own approvals; travel
managers (corporate.policies_manage) can set cover for others. Self-approval stays impossible.
"""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator

from app.core import audit
from app.core.auth import CurrentPrincipal
from app.core.db import UnitOfWork, Uow
from app.core.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.modules.agency.access import Agent
from app.modules.corporate.access import can, require_corporate

router = APIRouter(prefix="/v1/corporate/delegations", tags=["corporate"])


class DelegationCreate(BaseModel):
    delegate_user_id: UUID
    delegator_user_id: UUID | None = Field(None, description="Whose approvals; omit for your own "
                                                             "(others' need corporate.policies_manage)")
    starts_at: datetime | None = Field(None, description="Defaults to now")
    ends_at: datetime
    note: str | None = Field(None, max_length=200)

    @model_validator(mode="after")
    def _window(self) -> "DelegationCreate":
        if self.ends_at <= (self.starts_at or datetime.now(UTC)):
            raise ValueError("ends_at must be after the start")
        return self


class DelegationOut(BaseModel):
    id: UUID
    delegator_user_id: UUID
    delegator_name: str | None
    delegate_user_id: UUID
    delegate_name: str | None
    starts_at: datetime
    ends_at: datetime
    note: str | None
    active: bool
    revoked_at: datetime | None


DELEGATION_SQL = """
    select d.id, d.delegator_user_id, coalesce(a.full_name, a.email::text) as delegator_name,
           d.delegate_user_id, coalesce(b.full_name, b.email::text) as delegate_name, d.starts_at, d.ends_at, d.note,
           (d.revoked_at is null and d.starts_at <= now() and d.ends_at > now()) as active, d.revoked_at
    from public.corporate_approval_delegations d
    join public.user_profiles a on a.id = d.delegator_user_id
    join public.user_profiles b on b.id = d.delegate_user_id
"""


async def _active_member(uow: UnitOfWork, partner_id: UUID, user_id: UUID) -> bool:
    async with uow.system():
        return bool((await uow.execute(
            "select exists (select 1 from public.b2b_partner_users where partner_id = :p and user_id = :u "
            "and status = 'active')", {"p": partner_id, "u": user_id})).scalar())


async def _list(uow: UnitOfWork, agent: Agent, *, everyone: bool) -> list[DelegationOut]:
    async with uow.system():
        rows = (await uow.execute(
            DELEGATION_SQL + """ where d.partner_id = :p and d.ends_at > now() - interval '30 days'
                         and (:all or d.delegator_user_id = :u or d.delegate_user_id = :u)
                       order by d.starts_at desc limit 100""",
            {"p": agent.partner_id, "u": agent.user_id, "all": everyone})).all()
    return [DelegationOut(**r._mapping) for r in rows]


@router.get("", response_model=list[DelegationOut],
            summary="Delegations I gave or hold (travel managers see everyone's), recent and upcoming")
async def list_delegations(principal: CurrentPrincipal, uow: Uow) -> list[DelegationOut]:
    agent = await require_corporate(uow)
    return await _list(uow, agent, everyone=await can(uow, agent, "corporate.policies_manage"))


@router.post("", status_code=201, response_model=list[DelegationOut], summary="Hand approvals to a colleague")
async def create_delegation(body: DelegationCreate, principal: CurrentPrincipal, uow: Uow) -> list[DelegationOut]:
    agent = await require_corporate(uow)
    manager = await can(uow, agent, "corporate.policies_manage")
    delegator = body.delegator_user_id or agent.user_id
    if delegator != agent.user_id and not manager:
        raise Forbidden("Only travel managers can set cover for someone else")
    if delegator == body.delegate_user_id:
        raise Unprocessable("Choose someone else to cover")
    for who in (delegator, body.delegate_user_id):
        if not await _active_member(uow, agent.partner_id, who):
            raise NotFound("That person is not an active member of this company")
    async with uow.system():
        clash = (await uow.execute(
            """select 1 from public.corporate_approval_delegations
               where partner_id = :p and delegator_user_id = :d and revoked_at is null
                 and tstzrange(starts_at, ends_at) && tstzrange(:s, :e)""",
            {"p": agent.partner_id, "d": delegator, "s": body.starts_at or datetime.now(UTC),
             "e": body.ends_at})).first()
        if clash:
            raise Conflict("There is already cover for these dates; end it first", extra={"code": "overlapping"})
        did = (await uow.execute(
            """insert into public.corporate_approval_delegations
                 (partner_id, delegator_user_id, delegate_user_id, starts_at, ends_at, note, created_by)
               values (:p, :d, :to, coalesce(cast(:s as timestamptz), now()), :e, :n, :by) returning id""",
            {"p": agent.partner_id, "d": delegator, "to": body.delegate_user_id, "s": body.starts_at,
             "e": body.ends_at, "n": body.note, "by": agent.user_id})).scalar_one()
    await audit.record(uow, action="corporate.approvals_delegated", resource_type="partner",
                       resource_id=agent.partner_id, tenant_id=agent.tenant_id,
                       metadata={"delegation_id": str(did), "delegator": str(delegator),
                                 "delegate": str(body.delegate_user_id), "ends_at": body.ends_at.isoformat()})
    return await _list(uow, agent, everyone=manager)


@router.post("/{delegation_id}/end", response_model=list[DelegationOut], summary="End cover early")
async def end_delegation(delegation_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[DelegationOut]:
    agent = await require_corporate(uow)
    manager = await can(uow, agent, "corporate.policies_manage")
    async with uow.system():
        d = (await uow.execute(
            "select * from public.corporate_approval_delegations where id = :id and partner_id = :p",
            {"id": delegation_id, "p": agent.partner_id})).first()
        if d is None or not (manager or agent.user_id in (d.delegator_user_id, d.delegate_user_id)):
            raise NotFound("Delegation not found")
        if d.revoked_at is None:
            await uow.execute("update public.corporate_approval_delegations set revoked_at = now() where id = :id",
                              {"id": delegation_id})
    await audit.record(uow, action="corporate.approvals_delegation_ended", resource_type="partner",
                       resource_id=agent.partner_id, tenant_id=agent.tenant_id,
                       metadata={"delegation_id": str(delegation_id)})
    return await _list(uow, agent, everyone=manager)
