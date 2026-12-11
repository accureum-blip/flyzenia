"""Corporate set-up: cost centres, travel policies, departments and approval rules."""

from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.modules.agency.access import Agent
from app.modules.corporate.access import can
from app.modules.corporate.schemas import (
    ApprovalRuleIn,
    ApprovalRuleOut,
    ApprovalRuleUpdate,
    CompanyUser,
    CostCentreIn,
    CostCentreOut,
    CostCentreUpdate,
    DepartmentIn,
    DepartmentOut,
    DepartmentUpdate,
    PolicyIn,
    PolicyOut,
    PolicyUpdate,
    SetupOut,
)


# ------------------------------------------------------------------ reads --
async def cost_centres(uow: UnitOfWork, partner_id: UUID) -> list[CostCentreOut]:
    async with uow.system():
        rows = await uow.execute("select id, code, name, status from public.corporate_cost_centres "
                                 "where partner_id = :p order by status, code", {"p": partner_id})
        return [CostCentreOut(**r._mapping) for r in rows]


async def policies(uow: UnitOfWork, partner_id: UUID, currency: str) -> list[PolicyOut]:
    async with uow.system():
        rows = await uow.execute(
            """select id, name, is_default, status, max_cabin, long_haul_minutes, long_haul_max_cabin,
                      max_fare_amount, min_advance_days, refundable_only, blocked_carriers, notes
               from public.corporate_travel_policies where partner_id = :p
               order by status, is_default desc, name""", {"p": partner_id})
        return [PolicyOut(**r._mapping, currency=currency) for r in rows]


async def departments(uow: UnitOfWork, partner_id: UUID) -> list[DepartmentOut]:
    async with uow.system():
        rows = await uow.execute(
            """select d.id, d.name, d.status, d.cost_centre_id, cc.code as cost_centre_code, d.policy_id,
                      p.name as policy_name, d.approver_user_id,
                      coalesce(u.full_name, u.email::text) as approver_name,
                      (select count(*) from public.corporate_employees e
                        where e.department_id = d.id and e.status = 'active') as employee_count
               from public.corporate_departments d
               left join public.corporate_cost_centres cc on cc.id = d.cost_centre_id
               left join public.corporate_travel_policies p on p.id = d.policy_id
               left join public.user_profiles u on u.id = d.approver_user_id
               where d.partner_id = :p order by d.status, d.name""", {"p": partner_id})
        return [DepartmentOut(**r._mapping) for r in rows]


async def approval_rules(uow: UnitOfWork, partner_id: UUID, currency: str) -> list[ApprovalRuleOut]:
    async with uow.system():
        rows = await uow.execute(
            """select r.id, r.name, r.status, r.department_id, d.name as department_name, r.trigger,
                      r.amount_threshold, r.approver, r.approver_user_id,
                      coalesce(u.full_name, u.email::text) as approver_name, r.priority
               from public.corporate_approval_rules r
               left join public.corporate_departments d on d.id = r.department_id
               left join public.user_profiles u on u.id = r.approver_user_id
               where r.partner_id = :p order by r.status, r.priority, r.name""", {"p": partner_id})
        return [ApprovalRuleOut(**r._mapping, currency=currency) for r in rows]


async def company_users(uow: UnitOfWork, partner_id: UUID) -> list[CompanyUser]:
    async with uow.system():
        rows = await uow.execute(
            """select m.user_id, coalesce(u.full_name, u.email::text) as name, u.email::text as email,
                      exists (select 1 from public.user_role_assignments a
                              join public.role_permissions rp on rp.role_id = a.role_id
                              where a.user_id = m.user_id and a.revoked_at is null
                                and rp.permission_code = 'corporate.approve'
                                and app.scope_partner(a.scope_type, a.scope_id) = :p) as can_approve
               from public.b2b_partner_users m join public.user_profiles u on u.id = m.user_id
               where m.partner_id = :p and m.status = 'active' order by 2""", {"p": partner_id})
        return [CompanyUser(**r._mapping) for r in rows]


async def get_setup(uow: UnitOfWork, agent: Agent) -> SetupOut:
    pid, cur = agent.partner_id, agent.currency
    return SetupOut(
        partner_id=pid, company_name=agent.partner_name, currency=cur,
        can_manage=await can(uow, agent, "corporate.policies_manage"),
        cost_centres=await cost_centres(uow, pid), policies=await policies(uow, pid, cur),
        departments=await departments(uow, pid), approval_rules=await approval_rules(uow, pid, cur),
        users=await company_users(uow, pid))


# ---------------------------------------------------------------- checks --
async def _owned(uow: UnitOfWork, table: str, row_id: UUID | None, partner_id: UUID, label: str) -> None:
    """A referenced row must belong to the same company (and be active where that applies)."""
    if row_id is None:
        return
    async with uow.system():
        row = (await uow.execute(f"select status from public.{table} where id = :id and partner_id = :p",
                                 {"id": row_id, "p": partner_id})).first()
    if row is None:
        raise Unprocessable(f"Unknown {label}", extra={"code": f"unknown_{label.replace(' ', '_')}"})
    if row.status not in ("active",):
        raise Unprocessable(f"That {label} is {row.status}", extra={"code": f"inactive_{label.replace(' ', '_')}"})


async def _member(uow: UnitOfWork, user_id: UUID | None, partner_id: UUID) -> None:
    if user_id is None:
        return
    async with uow.system():
        ok = (await uow.execute("select 1 from public.b2b_partner_users where user_id = :u and partner_id = :p "
                                "and status = 'active'", {"u": user_id, "p": partner_id})).first()
    if ok is None:
        raise Unprocessable("The approver must be an active user of this company", extra={"code": "unknown_user"})


async def _audit(uow: UnitOfWork, agent: Agent, action: str, kind: str, rid: UUID, before: Any, after: Any) -> None:
    await audit.record(uow, action=action, resource_type=kind, resource_id=rid, tenant_id=agent.tenant_id,
                       before=before, after=after, metadata={"partner_id": str(agent.partner_id)})


async def _one(uow: UnitOfWork, table: str, row_id: UUID, partner_id: UUID) -> Any:
    async with uow.system():
        row = (await uow.execute(f"select * from public.{table} where id = :id and partner_id = :p for update",
                                 {"id": row_id, "p": partner_id})).first()
    if row is None:
        raise NotFound("Not found")
    return row


def _snapshot(row: Any) -> dict[str, Any]:
    return {k: (str(v) if v is not None and not isinstance(v, bool | int | list) else v)
            for k, v in row._mapping.items() if k not in ("created_at", "updated_at")}


# ---------------------------------------------------------- cost centres --
async def create_cost_centre(uow: UnitOfWork, agent: Agent, body: CostCentreIn) -> None:
    async with uow.system():
        row = (await uow.execute(
            "insert into public.corporate_cost_centres (partner_id, code, name) values (:p, :c, :n) "
            "on conflict (partner_id, code) do nothing returning id",
            {"p": agent.partner_id, "c": body.code.upper(), "n": body.name})).first()
    if row is None:
        raise Conflict("A cost centre with that code exists", extra={"code": "duplicate_code"})
    await _audit(uow, agent, "corporate.cost_centre_created", "corporate_cost_centre", row.id, None,
                 body.model_dump(mode="json"))


async def update_cost_centre(uow: UnitOfWork, agent: Agent, cc_id: UUID, body: CostCentreUpdate) -> None:
    before = await _one(uow, "corporate_cost_centres", cc_id, agent.partner_id)
    async with uow.system():
        await uow.execute("update public.corporate_cost_centres set name = coalesce(:n, name), "
                          "status = coalesce(:s, status) where id = :id", {"id": cc_id, "n": body.name,
                                                                            "s": body.status})
    await _audit(uow, agent, "corporate.cost_centre_updated", "corporate_cost_centre", cc_id, _snapshot(before),
                 body.model_dump(mode="json", exclude_none=True))


# -------------------------------------------------------------- policies --
_POLICY_COLS = ("name", "is_default", "max_cabin", "long_haul_minutes", "long_haul_max_cabin", "max_fare_amount",
                "min_advance_days", "refundable_only", "blocked_carriers", "notes")


async def _clear_default(uow: UnitOfWork, partner_id: UUID, keep: UUID | None) -> None:
    await uow.execute("update public.corporate_travel_policies set is_default = false where partner_id = :p "
                      "and is_default and id is distinct from :keep", {"p": partner_id, "keep": keep})


async def create_policy(uow: UnitOfWork, agent: Agent, body: PolicyIn) -> UUID:
    data = body.model_dump()
    async with uow.system():
        if (await uow.execute("select 1 from public.corporate_travel_policies where partner_id = :p and name = :n",
                              {"p": agent.partner_id, "n": body.name})).first():
            raise Conflict("A policy with that name exists", extra={"code": "duplicate_name"})
        first = (await uow.execute("select not exists (select 1 from public.corporate_travel_policies "
                                   "where partner_id = :p and status = 'active')", {"p": agent.partner_id})).scalar()
        data["is_default"] = body.is_default or bool(first)   # the first policy is the default
        if data["is_default"]:
            await _clear_default(uow, agent.partner_id, None)
        pid = (await uow.execute(
            f"""insert into public.corporate_travel_policies (partner_id, created_by, {', '.join(_POLICY_COLS)})
                values (:partner, :by, {', '.join(':' + c for c in _POLICY_COLS)}) returning id""",
            {**data, "partner": agent.partner_id, "by": agent.user_id})).scalar_one()
    await _audit(uow, agent, "corporate.policy_created", "corporate_travel_policy", pid, None,
                 body.model_dump(mode="json"))
    return pid


async def update_policy(uow: UnitOfWork, agent: Agent, policy_id: UUID, body: PolicyUpdate) -> None:
    before = await _one(uow, "corporate_travel_policies", policy_id, agent.partner_id)
    if body.status == "archived":
        if before.is_default:
            raise Conflict("Make another policy the default before archiving this one",
                           extra={"code": "policy_is_default"})
        async with uow.system():
            used = (await uow.execute(
                """select exists (select 1 from public.corporate_departments d
                                  where d.policy_id = :id and d.status = 'active')
                       or exists (select 1 from public.corporate_employees e
                                  where e.policy_id = :id and e.status = 'active')""",
                {"id": policy_id})).scalar()
        if used:
            raise Conflict("Departments or employees still use this policy", extra={"code": "policy_in_use"})
    if before.is_default and not body.is_default:
        raise Conflict("Make another policy the default instead", extra={"code": "policy_is_default"})
    data = body.model_dump()
    async with uow.system():
        if body.is_default:
            await _clear_default(uow, agent.partner_id, policy_id)
        await uow.execute(
            f"""update public.corporate_travel_policies
                set {', '.join(f'{c} = :{c}' for c in _POLICY_COLS)}, status = :status where id = :id""",
            {**data, "id": policy_id})
    await _audit(uow, agent, "corporate.policy_updated", "corporate_travel_policy", policy_id, _snapshot(before),
                 body.model_dump(mode="json"))


# ----------------------------------------------------------- departments --
async def _check_department(uow: UnitOfWork, agent: Agent, body: DepartmentIn) -> None:
    await _owned(uow, "corporate_cost_centres", body.cost_centre_id, agent.partner_id, "cost centre")
    await _owned(uow, "corporate_travel_policies", body.policy_id, agent.partner_id, "policy")
    await _member(uow, body.approver_user_id, agent.partner_id)


async def create_department(uow: UnitOfWork, agent: Agent, body: DepartmentIn) -> None:
    await _check_department(uow, agent, body)
    async with uow.system():
        row = (await uow.execute(
            """insert into public.corporate_departments (partner_id, name, cost_centre_id, policy_id, approver_user_id)
               values (:p, :n, :cc, :pol, :appr) on conflict (partner_id, name) do nothing returning id""",
            {"p": agent.partner_id, "n": body.name, "cc": body.cost_centre_id, "pol": body.policy_id,
             "appr": body.approver_user_id})).first()
    if row is None:
        raise Conflict("A department with that name exists", extra={"code": "duplicate_name"})
    await _audit(uow, agent, "corporate.department_created", "corporate_department", row.id, None,
                 body.model_dump(mode="json"))


async def update_department(uow: UnitOfWork, agent: Agent, dept_id: UUID, body: DepartmentUpdate) -> None:
    before = await _one(uow, "corporate_departments", dept_id, agent.partner_id)
    await _check_department(uow, agent, body)
    async with uow.system():
        await uow.execute(
            """update public.corporate_departments set name = :n, cost_centre_id = :cc, policy_id = :pol,
                 approver_user_id = :appr, status = :s where id = :id""",
            {"id": dept_id, "n": body.name, "cc": body.cost_centre_id, "pol": body.policy_id,
             "appr": body.approver_user_id, "s": body.status})
    await _audit(uow, agent, "corporate.department_updated", "corporate_department", dept_id, _snapshot(before),
                 body.model_dump(mode="json"))


# -------------------------------------------------------- approval rules --
_RULE_COLS = ("name", "department_id", "trigger", "amount_threshold", "approver", "approver_user_id", "priority")


async def _check_rule(uow: UnitOfWork, agent: Agent, body: ApprovalRuleIn) -> None:
    await _owned(uow, "corporate_departments", body.department_id, agent.partner_id, "department")
    await _member(uow, body.approver_user_id, agent.partner_id)


async def create_rule(uow: UnitOfWork, agent: Agent, body: ApprovalRuleIn) -> None:
    await _check_rule(uow, agent, body)
    async with uow.system():
        rid = (await uow.execute(
            f"""insert into public.corporate_approval_rules (partner_id, created_by, {', '.join(_RULE_COLS)})
                values (:partner, :by, {', '.join(':' + c for c in _RULE_COLS)}) returning id""",
            {**body.model_dump(), "partner": agent.partner_id, "by": agent.user_id})).scalar_one()
    await _audit(uow, agent, "corporate.approval_rule_created", "corporate_approval_rule", rid, None,
                 body.model_dump(mode="json"))


async def update_rule(uow: UnitOfWork, agent: Agent, rule_id: UUID, body: ApprovalRuleUpdate) -> None:
    before = await _one(uow, "corporate_approval_rules", rule_id, agent.partner_id)
    await _check_rule(uow, agent, body)
    async with uow.system():
        await uow.execute(
            f"""update public.corporate_approval_rules
                set {', '.join(f'{c} = :{c}' for c in _RULE_COLS)}, status = :status where id = :id""",
            {**body.model_dump(), "id": rule_id})
    await _audit(uow, agent, "corporate.approval_rule_updated", "corporate_approval_rule", rule_id,
                 _snapshot(before), body.model_dump(mode="json"))
