"""Corporate employees: the people who travel (blueprint §4.3).

Personal and passport details live in a traveller record under the company's
customer profile, so bookings reuse the same encrypted storage as agency
customers. Department, cost centre and policy resolve as:
  cost centre: employee's own > department's
  policy:      employee's own > department's > company default
"""

from typing import Any
from uuid import UUID

from app.core import audit
from app.core.crypto import encrypt_pii, last4
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.modules.agency.access import Agent
from app.modules.agency.customers import insert_traveller
from app.modules.agency.schemas import TravellerIn
from app.modules.corporate.access import can
from app.modules.corporate.schemas import EmployeeIn, EmployeeOut, EmployeeUpdate
from app.modules.corporate.setup import _owned

EMPLOYEE_SQL = """
    select e.id, e.email, t.title, t.given_name, t.family_name, t.date_of_birth, t.gender::text as gender,
           t.nationality, t.document_number_last4, t.document_expiry, e.employee_number, e.job_title, e.status,
           e.user_id, e.department_id, d.name as department_name,
           coalesce(e.cost_centre_id, d.cost_centre_id) as cost_centre_id, cc.code as cost_centre_code,
           pol.id as policy_id, pol.name as policy_name, e.manager_employee_id,
           e.cost_centre_id as own_cost_centre_id, e.policy_id as own_policy_id,
           mt.given_name || ' ' || mt.family_name as manager_name, e.traveller_id, e.partner_id,
           d.approver_user_id as department_approver_user_id, m.user_id as manager_user_id,
           (select a.status from public.b2b_partner_users a where a.user_id = m.user_id) as manager_membership
    from public.corporate_employees e
    join public.travellers t on t.id = e.traveller_id
    left join public.corporate_departments d on d.id = e.department_id
    left join public.corporate_cost_centres cc on cc.id = coalesce(e.cost_centre_id, d.cost_centre_id)
    left join public.corporate_travel_policies pol on pol.id = coalesce(
        e.policy_id, d.policy_id,
        (select x.id from public.corporate_travel_policies x
          where x.partner_id = e.partner_id and x.is_default and x.status = 'active'))
    left join public.corporate_employees m on m.id = e.manager_employee_id
    left join public.travellers mt on mt.id = m.traveller_id
"""


def to_out(r: Any) -> EmployeeOut:
    data = {k: v for k, v in r._mapping.items() if k in EmployeeOut.model_fields}
    masked = f"•••• {r.document_number_last4}" if r.document_number_last4 else None
    return EmployeeOut(**data, document_number_masked=masked)


async def employee_row(uow: UnitOfWork, partner_id: UUID, employee_id: UUID) -> Any:
    async with uow.system():
        row = (await uow.execute(EMPLOYEE_SQL + " where e.id = :id and e.partner_id = :p",
                                 {"id": employee_id, "p": partner_id})).first()
    if row is None:
        raise NotFound("Employee not found")
    return row


async def my_employee_row(uow: UnitOfWork, agent: Agent) -> Any | None:
    async with uow.system():
        return (await uow.execute(EMPLOYEE_SQL + " where e.user_id = :u and e.partner_id = :p",
                                  {"u": agent.user_id, "p": agent.partner_id})).first()


async def can_see_people(uow: UnitOfWork, agent: Agent) -> bool:
    for perm in ("corporate.policies_manage", "corporate.approve", "bookings.create"):
        if await can(uow, agent, perm):
            return True
    return False


async def list_employees(uow: UnitOfWork, agent: Agent, q: str | None, include_inactive: bool) -> list[EmployeeOut]:
    if not await can_see_people(uow, agent):
        raise Forbidden("You can only see your own traveller profile")
    async with uow.system():
        rows = await uow.execute(
            EMPLOYEE_SQL + """ where e.partner_id = :p and (:all or e.status = 'active')
              and (cast(:q as text) is null or e.email ilike '%' || :q || '%'
                   or (t.given_name || ' ' || t.family_name) ilike '%' || :q || '%'
                   or e.employee_number ilike '%' || :q || '%')
            order by e.status, t.family_name, t.given_name limit 500""",
            {"p": agent.partner_id, "all": include_inactive, "q": q})
        return [to_out(r) for r in rows]


async def company_customer(uow: UnitOfWork, agent: Agent) -> UUID:
    """The company's own customer profile (holds employees' traveller records); created on first use."""
    async with uow.system():
        await uow.execute("select 1 from public.b2b_partners where id = :p for update", {"p": agent.partner_id})
        cid = (await uow.execute(
            "select id from public.customers where owner_partner_id = :p and customer_type = 'company' "
            "order by created_at limit 1", {"p": agent.partner_id})).scalar()
        if cid is None:
            cid = (await uow.execute(
                """insert into public.customers (tenant_id, owner_partner_id, full_name, customer_type,
                                                 created_by_user_id)
                   values (:t, :p, :n, 'company', :u) returning id""",
                {"t": agent.tenant_id, "p": agent.partner_id, "n": agent.partner_name, "u": agent.user_id}
            )).scalar_one()
    return cid


async def _check_refs(uow: UnitOfWork, agent: Agent, body: EmployeeIn, employee_id: UUID | None) -> None:
    await _owned(uow, "corporate_departments", body.department_id, agent.partner_id, "department")
    await _owned(uow, "corporate_cost_centres", body.cost_centre_id, agent.partner_id, "cost centre")
    await _owned(uow, "corporate_travel_policies", body.policy_id, agent.partner_id, "policy")
    if body.manager_employee_id is None:
        return
    if body.manager_employee_id == employee_id:
        raise Unprocessable("An employee cannot be their own line manager", extra={"code": "manager_cycle"})
    await _owned(uow, "corporate_employees", body.manager_employee_id, agent.partner_id, "manager")
    if employee_id is not None:   # walk up the chain: it must not come back to this employee
        async with uow.system():
            cycle = (await uow.execute(
                """with recursive chain(id, depth) as (
                     select cast(:m as uuid), 0
                     union all
                     select e.manager_employee_id, c.depth + 1 from chain c
                     join public.corporate_employees e on e.id = c.id
                     where e.manager_employee_id is not null and c.depth < 50)
                   select exists (select 1 from chain where id = :e)""",
                {"m": body.manager_employee_id, "e": employee_id})).scalar()
        if cycle:
            raise Unprocessable("That line manager reports to this employee", extra={"code": "manager_cycle"})


async def _linked_user(uow: UnitOfWork, agent: Agent, email: str, link: bool) -> UUID | None:
    if not link:
        return None
    async with uow.system():
        return (await uow.execute(
            """select m.user_id from public.b2b_partner_users m join public.user_profiles u on u.id = m.user_id
               where m.partner_id = :p and lower(u.email::text) = lower(:e) and m.status <> 'deactivated'
                 and not exists (select 1 from public.corporate_employees x where x.user_id = m.user_id)""",
            {"p": agent.partner_id, "e": email})).scalar()


def _traveller(body: EmployeeIn) -> TravellerIn:
    return TravellerIn(title=body.title, given_name=body.given_name, family_name=body.family_name,
                       date_of_birth=body.date_of_birth, gender=body.gender, nationality=body.nationality,
                       document_type="passport" if body.document_number else None,
                       document_number=body.document_number, document_expiry=body.document_expiry,
                       document_country=body.nationality if body.document_number else None)


async def create_employee(uow: UnitOfWork, agent: Agent, body: EmployeeIn) -> EmployeeOut:
    await _check_refs(uow, agent, body, None)
    email = body.email.strip().lower()
    async with uow.system():
        if (await uow.execute("select 1 from public.corporate_employees where partner_id = :p and lower(email) = :e",
                              {"p": agent.partner_id, "e": email})).first():
            raise Conflict("An employee with that email exists", extra={"code": "duplicate_email"})
        if body.employee_number and (await uow.execute(
                "select 1 from public.corporate_employees where partner_id = :p and employee_number = :n",
                {"p": agent.partner_id, "n": body.employee_number})).first():
            raise Conflict("That employee number is taken", extra={"code": "duplicate_employee_number"})
    customer_id = await company_customer(uow, agent)
    traveller_id = await insert_traveller(uow, customer_id, _traveller(body))
    user_id = await _linked_user(uow, agent, email, body.link_user)
    async with uow.system():
        eid = (await uow.execute(
            """insert into public.corporate_employees
                 (partner_id, user_id, traveller_id, email, employee_number, job_title, department_id,
                  cost_centre_id, policy_id, manager_employee_id, created_by)
               values (:p, :u, :t, :e, :n, :j, :d, :cc, :pol, :m, :by) returning id""",
            {"p": agent.partner_id, "u": user_id, "t": traveller_id, "e": email, "n": body.employee_number,
             "j": body.job_title, "d": body.department_id, "cc": body.cost_centre_id, "pol": body.policy_id,
             "m": body.manager_employee_id, "by": agent.user_id})).scalar_one()
    await audit.record(uow, action="corporate.employee_created", resource_type="corporate_employee", resource_id=eid,
                       tenant_id=agent.tenant_id,
                       after=body.model_dump(mode="json", exclude={"document_number"}),
                       metadata={"partner_id": str(agent.partner_id), "linked_user": str(user_id) if user_id else None})
    return to_out(await employee_row(uow, agent.partner_id, eid))


async def update_employee(uow: UnitOfWork, agent: Agent, employee_id: UUID, body: EmployeeUpdate) -> EmployeeOut:
    before = await employee_row(uow, agent.partner_id, employee_id)
    await _check_refs(uow, agent, body, employee_id)
    email = body.email.strip().lower()
    t = _traveller(body)
    keep_doc = body.document_number is None
    async with uow.system():
        clash = (await uow.execute(
            "select 1 from public.corporate_employees where partner_id = :p and lower(email) = :e and id <> :id",
            {"p": agent.partner_id, "e": email, "id": employee_id})).first()
        if clash:
            raise Conflict("An employee with that email exists", extra={"code": "duplicate_email"})
        await uow.execute(
            """update public.travellers set title = :title, given_name = :given, family_name = :family,
                      date_of_birth = :dob, gender = cast(:gender as public.gender), nationality = :nat,
                      document_expiry = :exp,
                      document_type = case when :keep then document_type else :dt end,
                      document_country = case when :keep then coalesce(document_country, :nat) else :dc end,
                      document_number_enc = case when :keep then document_number_enc else :enc end,
                      document_number_last4 = case when :keep then document_number_last4 else :l4 end
               where id = :id""",
            {"title": t.title, "given": t.given_name.strip(), "family": t.family_name.strip(),
             "dob": t.date_of_birth, "gender": t.gender, "nat": t.nationality, "exp": t.document_expiry,
             "keep": keep_doc, "dt": t.document_type, "dc": t.document_country,
             "enc": encrypt_pii(t.document_number), "l4": last4(t.document_number), "id": before.traveller_id})
        user_id = before.user_id or await _linked_user(uow, agent, email, body.link_user)
        await uow.execute(
            """update public.corporate_employees set email = :e, employee_number = :n, job_title = :j,
                 department_id = :d, cost_centre_id = :cc, policy_id = :pol, manager_employee_id = :m,
                 status = :s, user_id = :u where id = :id""",
            {"e": email, "n": body.employee_number, "j": body.job_title, "d": body.department_id,
             "cc": body.cost_centre_id, "pol": body.policy_id, "m": body.manager_employee_id, "s": body.status,
             "u": user_id, "id": employee_id})
    await audit.record(uow, action="corporate.employee_updated", resource_type="corporate_employee",
                       resource_id=employee_id, tenant_id=agent.tenant_id,
                       before=to_out(before).model_dump(mode="json"),
                       after=body.model_dump(mode="json", exclude={"document_number"}),
                       metadata={"partner_id": str(agent.partner_id), "passport_changed": not keep_doc})
    return to_out(await employee_row(uow, agent.partner_id, employee_id))
