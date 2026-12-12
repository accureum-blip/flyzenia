"""Partner self-service for API access: ask for a new API client or a plan change; staff approve or decline.

Approving a new-client request registers the client (as staff would) on the requested plan; approving a plan
change moves the client to the new plan from today. The requester is emailed the decision either way.
"""

from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, NotFound, Unauthenticated, Unprocessable
from app.modules.apidist import clients
from app.modules.apidist.schemas import (
    AccessDecision,
    AccessRequestIn,
    AccessRequestOut,
    ApiClientCreate,
    ApiPlanOut,
)
from app.modules.notifications.service import queue_email

SQL = """
    select r.*, coalesce(p.trading_name, p.legal_name) as partner_name, c.name as current_client_name,
           (select pl.code from public.api_subscriptions s join public.api_plans pl on pl.id = s.plan_id
             where s.api_client_id = r.api_client_id and s.ends_on is null) as current_plan_code,
           u.email as requested_by_email
    from public.api_access_requests r
    join public.b2b_partners p on p.id = r.partner_id
    left join public.api_clients c on c.id = r.api_client_id
    left join public.user_profiles u on u.id = r.requested_by
"""


def _out(r: Any) -> AccessRequestOut:
    return AccessRequestOut(**r._mapping)


async def _require_partner(uow: UnitOfWork) -> UUID:
    if uow.principal is None:
        raise Unauthenticated()
    pid = uow.principal.partner_id
    if pid is None:
        raise Forbidden("You are not a member of a partner account", extra={"code": "not_partner_member"})
    if not await uow.has_permission(clients.PERMISSION, "partner", pid):
        raise Forbidden(f"Missing permission '{clients.PERMISSION}'")
    return pid


async def available_plans(uow: UnitOfWork) -> list[ApiPlanOut]:
    """Active plans, for partners choosing what to ask for."""
    await _require_partner(uow)
    async with uow.system():
        rows = (await uow.execute(clients.PLAN_SQL + " where p.is_active order by p.monthly_fee")).all()
    return [clients._plan(r) for r in rows]


async def _active_plan(uow: UnitOfWork, code: str) -> None:
    if not (await uow.execute("select 1 from public.api_plans where code = :c and is_active", {"c": code})).first():
        raise Unprocessable("Choose an available plan", extra={"code": "unknown_plan"})


async def create(uow: UnitOfWork, body: AccessRequestIn) -> AccessRequestOut:
    pid = await _require_partner(uow)
    assert uow.principal is not None
    async with uow.system():
        await _active_plan(uow, body.plan_code)
        partner = (await uow.execute(
            "select tenant_id, partner_type::text as partner_type, status::text as status "
            "from public.b2b_partners where id = :p", {"p": pid})).one()
        if partner.partner_type not in ("agency", "wholesaler") or partner.status != "active":
            raise Unprocessable("API access is for active agencies and wholesalers", extra={"code": "partner_type"})
        if body.kind == "plan_change":
            if body.api_client_id is None:
                raise Unprocessable("Choose the API client", extra={"code": "client_required"})
            client = (await uow.execute("select partner_id from public.api_clients where id = :c",
                                        {"c": body.api_client_id})).first()
            if client is None or client.partner_id != pid:
                raise NotFound("API client not found")
            if (await uow.execute(
                    """select 1 from public.api_subscriptions s join public.api_plans pl on pl.id = s.plan_id
                       where s.api_client_id = :c and s.ends_on is null and pl.code = :p""",
                    {"c": body.api_client_id, "p": body.plan_code})).first():
                raise Conflict("The client is already on that plan", extra={"code": "same_plan"})
            if (await uow.execute(
                    "select 1 from public.api_access_requests where api_client_id = :c and status = 'pending'",
                    {"c": body.api_client_id})).first():
                raise Conflict("A plan change for this client is already waiting", extra={"code": "request_pending"})
        elif not body.client_name or not body.contact_email:
            raise Unprocessable("Give the client's name and a technical contact", extra={"code": "client_details"})
        else:
            pending = (await uow.execute(
                "select count(*) from public.api_access_requests where partner_id = :p and status = 'pending'",
                {"p": pid})).scalar_one()
            if pending >= 5:
                raise Conflict("You already have five requests waiting", extra={"code": "too_many_requests"})
        rid = (await uow.execute(
            """insert into public.api_access_requests
                 (tenant_id, partner_id, kind, api_client_id, plan_code, client_name, contact_email, note,
                  requested_by)
               values (:t, :p, :k, :c, :plan, :name, :email, :note, :by) returning id""",
            {"t": partner.tenant_id, "p": pid, "k": body.kind,
             "c": body.api_client_id if body.kind == "plan_change" else None, "plan": body.plan_code,
             "name": body.client_name.strip() if body.kind == "new_client" and body.client_name else None,
             "email": str(body.contact_email) if body.kind == "new_client" and body.contact_email else None,
             "note": (body.note or "").strip() or None, "by": uow.principal.user_id})).scalar_one()
        row = (await uow.execute(SQL + " where r.id = :id", {"id": rid})).one()
    await audit.record(uow, action="api_access.requested", resource_type="b2b_partner", resource_id=pid,
                       after={"request_id": str(rid), "kind": body.kind, "plan": body.plan_code})
    return _out(row)


async def mine(uow: UnitOfWork) -> list[AccessRequestOut]:
    pid = await _require_partner(uow)
    async with uow.system():
        rows = (await uow.execute(SQL + " where r.partner_id = :p order by r.created_at desc limit 100",
                                  {"p": pid})).all()
    return [_out(r) for r in rows]


async def withdraw(uow: UnitOfWork, request_id: UUID) -> AccessRequestOut:
    pid = await _require_partner(uow)
    async with uow.system():
        row = (await uow.execute(
            """update public.api_access_requests set status = 'withdrawn', decided_at = now()
               where id = :id and partner_id = :p and status = 'pending' returning id""",
            {"id": request_id, "p": pid})).first()
        if row is None:
            raise NotFound("No waiting request with that id")
        return _out((await uow.execute(SQL + " where r.id = :id", {"id": request_id})).one())


async def staff_list(uow: UnitOfWork, status: str | None) -> list[AccessRequestOut]:
    await clients.require_staff(uow)
    async with uow.system():
        rows = (await uow.execute(
            SQL + " where (cast(:s as text) is null or r.status = :s) order by r.created_at desc limit 200",
            {"s": status})).all()
    return [_out(r) for r in rows]


async def decide(uow: UnitOfWork, request_id: UUID, body: AccessDecision) -> AccessRequestOut:
    await clients.require_staff(uow)
    assert uow.principal is not None
    async with uow.system():
        r = (await uow.execute(SQL + " where r.id = :id for update of r", {"id": request_id})).first()
    if r is None:
        raise NotFound("Request not found")
    if r.status != "pending":
        raise Conflict(f"This request is already {r.status}", extra={"code": "already_decided"})
    if body.approve:
        if r.kind == "new_client":
            await clients.create_client(uow, ApiClientCreate(
                partner_id=r.partner_id, name=r.client_name, contact_email=r.contact_email, plan_code=r.plan_code))
        else:
            await clients.change_plan(uow, r.api_client_id, r.plan_code)
    elif not body.note:
        raise Unprocessable("Say why the request is declined", extra={"code": "note_required"})
    status = "approved" if body.approve else "declined"
    async with uow.system():
        await uow.execute(
            """update public.api_access_requests set status = :s, decision_note = :n, decided_by = :by,
                      decided_at = now() where id = :id""",
            {"s": status, "n": (body.note or "").strip() or None, "by": uow.principal.user_id, "id": request_id})
        row = (await uow.execute(SQL + " where r.id = :id", {"id": request_id})).one()
    what = f"a new API client “{r.client_name}”" if r.kind == "new_client" else \
        f"moving “{r.current_client_name}” to the {r.plan_code} plan"
    if r.requested_by_email:
        await queue_email(uow, tenant_id=r.tenant_id, template="api_access_decided",
                          recipient=str(r.requested_by_email),
                          payload={"what": what, "decision": status, "note": body.note or ""},
                          dedupe_key=f"api-access:{request_id}")
    await audit.record(uow, action=f"api_access.{status}", resource_type="b2b_partner", resource_id=r.partner_id,
                       after={"request_id": str(request_id), "kind": r.kind, "plan": r.plan_code, "note": body.note})
    return _out(row)
