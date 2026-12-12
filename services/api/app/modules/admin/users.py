"""Users & roles for platform staff (blueprint §6 "Roles & Permissions").

A directory of every account on the platform (staff, partner and corporate users, brand administrators, customers)
with their role assignments at every scope, the system role catalogue, and the staff lifecycle: invite a colleague
with a platform role, suspend and reactivate accounts.

Reading needs users.read at platform scope. Changing an account needs users.manage at platform scope; inviting
staff additionally needs roles.assign. Escalation guards: a caller may only invite with, or suspend a holder of,
platform roles whose permissions they hold themselves, and the platform always keeps one active super admin.
Role grants and revocations go through /v1/admin/role-assignments.
"""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.core import audit
from app.core.auth import CurrentPrincipal
from app.core.config import get_settings
from app.core.db import UnitOfWork, Uow
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.idempotency import run_idempotent
from app.core.permissions import require_permission
from app.core.supabase_admin import generate_invite_link
from app.modules.notifications.service import queue_email
from app.modules.whitelabel.schemas import EmailStr

router = APIRouter(prefix="/v1/admin", tags=["admin"])

ActorType = Literal["platform_staff", "partner_user", "corporate_user", "tenant_admin", "customer"]
AccountStatus = Literal["invited", "active", "pending", "suspended", "closed"]
PLATFORM_TENANT = UUID("00000000-0000-0000-0000-000000000001")
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=255)]


class RoleGrant(BaseModel):
    assignment_id: UUID
    role_code: str
    role_name: str
    scope_type: str
    scope_id: UUID | None
    scope_label: str = Field(description="Human name of the scope: 'Platform', a brand, partner, branch or team")


class UserRow(BaseModel):
    id: UUID
    email: str | None
    full_name: str | None
    actor_type: ActorType
    status: AccountStatus = Field(description="invited: never signed in since the invitation")
    tenant_id: UUID
    tenant_name: str
    partner_id: UUID | None
    partner_name: str | None
    roles: list[RoleGrant]
    mfa_enabled: bool
    last_sign_in_at: datetime | None
    created_at: datetime


class UserList(BaseModel):
    items: list[UserRow]
    total: int
    counts: dict[str, int] = Field(description="Accounts per actor type, ignoring the actor_type filter")


class GrantHistory(RoleGrant):
    granted_at: datetime
    granted_by_name: str | None
    expires_at: datetime | None
    revoked_at: datetime | None
    revoked_by_name: str | None


class ActivityEntry(BaseModel):
    id: int
    occurred_at: datetime
    action: str
    resource_type: str
    resource_id: str | None
    actor_name: str | None
    by_this_user: bool


class AssignableRole(BaseModel):
    code: str
    name: str


class UserDetail(UserRow):
    phone: str | None
    invited_at: datetime | None
    email_confirmed_at: datetime | None
    history: list[GrantHistory] = Field(description="Every assignment, active and revoked, newest first")
    activity: list[ActivityEntry] = Field(description="Recent audit entries by or about this user")
    can_manage: bool = Field(description="The caller may suspend or reactivate this account")
    assignable_roles: list[AssignableRole] = Field(
        description="Platform roles the caller may grant this user (staff only)")


class StaffInvite(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    role_code: str = Field(pattern=r"^[a-z][a-z0-9_]*$")


class RoleOut(BaseModel):
    id: UUID
    code: str
    name: str
    description: str | None
    scope_type: str
    is_system: bool
    permissions: list[str]
    active_assignments: int


class PermissionOut(BaseModel):
    code: str
    category: str
    description: str


class RoleCatalogue(BaseModel):
    roles: list[RoleOut]
    permissions: list[PermissionOut]


SCOPE_LABEL_SQL = """
    case a.scope_type
      when 'platform' then 'Platform'
      when 'tenant' then (select name from public.tenants where id = a.scope_id)
      when 'partner' then (select coalesce(trading_name, legal_name) from public.b2b_partners where id = a.scope_id)
      when 'branch' then (select coalesce(p.trading_name, p.legal_name) || ' · ' || b.name from public.b2b_branches b
                          join public.b2b_partners p on p.id = b.partner_id where b.id = a.scope_id)
      when 'team' then (select coalesce(p.trading_name, p.legal_name) || ' · ' || t.name from public.b2b_teams t
                        join public.b2b_partners p on p.id = t.partner_id where t.id = a.scope_id)
    end
"""

_ROW_SQL = f"""
    select u.id, u.email::text as email, u.full_name, u.actor_type::text as actor_type, u.status::text as status,
           u.tenant_id, t.name as tenant_name, u.partner_id,
           coalesce(p.trading_name, p.legal_name) as partner_name, u.created_at,
           au.last_sign_in_at, au.invited_at, au.email_confirmed_at, u.phone,
           exists (select 1 from auth.mfa_factors f where f.user_id = u.id and f.status = 'verified') as mfa_enabled,
           coalesce((select jsonb_agg(jsonb_build_object(
                       'assignment_id', a.id, 'role_code', r.code, 'role_name', r.name,
                       'scope_type', a.scope_type, 'scope_id', a.scope_id,
                       'scope_label', coalesce({SCOPE_LABEL_SQL}, 'Unknown scope'))
                     order by a.scope_type, r.name)
                     from public.user_role_assignments a join public.roles r on r.id = a.role_id
                     where a.user_id = u.id and a.revoked_at is null
                       and (a.expires_at is null or a.expires_at > now())), '[]'::jsonb) as roles
    from public.user_profiles u
    join auth.users au on au.id = u.id
    join public.tenants t on t.id = u.tenant_id
    left join public.b2b_partners p on p.id = u.partner_id
"""

_FILTERS = """
    where (cast(:q as text) is null or u.email::text ilike '%' || cast(:q as text) || '%'
           or u.full_name ilike '%' || cast(:q as text) || '%')
      and (cast(:status as text) is null
           or (cast(:status as text) = 'invited' and u.status = 'active' and au.invited_at is not null
               and au.last_sign_in_at is null)
           or (cast(:status as text) <> 'invited' and u.status::text = cast(:status as text)
               and not (cast(:status as text) = 'active' and au.invited_at is not null
                        and au.last_sign_in_at is null)))
      and (cast(:role as text) is null or exists (
            select 1 from public.user_role_assignments a join public.roles r on r.id = a.role_id
            where a.user_id = u.id and a.revoked_at is null and r.code = cast(:role as text)))
      and (cast(:tenant as uuid) is null or u.tenant_id = cast(:tenant as uuid))
"""


def _status(r: Any) -> str:
    if r.status == "active" and r.invited_at is not None and r.last_sign_in_at is None:
        return "invited"
    return str(r.status)


def _row(r: Any) -> dict[str, Any]:
    return {"id": r.id, "email": r.email, "full_name": r.full_name, "actor_type": r.actor_type, "status": _status(r),
            "tenant_id": r.tenant_id, "tenant_name": r.tenant_name, "partner_id": r.partner_id,
            "partner_name": r.partner_name, "roles": r.roles, "mfa_enabled": r.mfa_enabled,
            "last_sign_in_at": r.last_sign_in_at, "created_at": r.created_at}


@router.get("/users", response_model=UserList, summary="Every account on the platform, with its roles")
async def list_users(
    principal: CurrentPrincipal, uow: Uow,
    q: str | None = Query(None, max_length=100, description="Name or email contains"),
    actor_type: ActorType | None = None,
    status: AccountStatus | None = None,
    role: str | None = Query(None, pattern=r"^[a-z][a-z0-9_]*$", description="Holds this role at any scope"),
    tenant_id: UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> UserList:
    await require_permission(uow, "users.read")
    args = {"q": q.strip() if q and q.strip() else None, "status": status, "role": role,
            "tenant": str(tenant_id) if tenant_id else None}
    async with uow.system():
        counts = {r.actor_type: r.n for r in (await uow.execute(
            "select u.actor_type::text as actor_type, count(*) as n from public.user_profiles u "
            "join auth.users au on au.id = u.id " + _FILTERS + " group by 1", args)).all()}
        typed = _FILTERS + " and (cast(:actor as text) is null or u.actor_type::text = cast(:actor as text))"
        rows = (await uow.execute(
            _ROW_SQL + typed + """ order by (u.actor_type = 'platform_staff') desc, u.full_name nulls last, u.email
                                   limit :limit offset :offset""",
            args | {"actor": actor_type, "limit": limit, "offset": offset})).all()
    total = counts.get(actor_type, 0) if actor_type else sum(counts.values())
    return UserList(items=[UserRow(**_row(r)) for r in rows], total=total, counts=counts)


async def _load(uow: UnitOfWork, user_id: UUID) -> Any:
    async with uow.system():
        row = (await uow.execute(_ROW_SQL + " where u.id = :id", {"id": user_id})).first()
    if row is None:
        raise NotFound("User not found")
    return row


async def _platform_role_ids(uow: UnitOfWork, user_id: UUID) -> list[Any]:
    async with uow.system():
        return list((await uow.execute(
            """select r.id, r.code from public.user_role_assignments a join public.roles r on r.id = a.role_id
               where a.user_id = :u and a.scope_type = 'platform' and a.revoked_at is null""",
            {"u": user_id})).all())


async def _missing(uow: UnitOfWork, role_id: UUID) -> list[str]:
    """Permissions of a platform role that the caller does not hold platform-wide (escalation guard)."""
    return list((await uow.execute(
        """select rp.permission_code from public.role_permissions rp where rp.role_id = :rid
             and not app.has_permission(rp.permission_code, 'platform', null)""", {"rid": role_id})).scalars().all())


async def _can_manage(uow: UnitOfWork, user_id: UUID) -> bool:
    """users.manage on the platform, not oneself, and every permission of the target's platform roles."""
    assert uow.principal is not None
    if user_id == uow.principal.user_id or not await uow.has_permission("users.manage"):
        return False
    for role in await _platform_role_ids(uow, user_id):
        if await _missing(uow, role.id):
            return False
    return True


async def _assignable(uow: UnitOfWork) -> list[AssignableRole]:
    """Platform roles the caller could grant without escalating their own rights."""
    if not await uow.has_permission("roles.assign"):
        return []
    rows = (await uow.execute(
        """select r.code, r.name from public.roles r
           where r.tenant_id is null and r.scope_type = 'platform'
             and not exists (select 1 from public.role_permissions rp where rp.role_id = r.id
                             and not app.has_permission(rp.permission_code, 'platform', null))
           order by r.name""")).all()
    return [AssignableRole(code=r.code, name=r.name) for r in rows]


@router.get("/users/{user_id}", response_model=UserDetail, summary="One account: roles, history and activity")
async def get_user(user_id: UUID, principal: CurrentPrincipal, uow: Uow) -> UserDetail:
    await require_permission(uow, "users.read")
    row = await _load(uow, user_id)
    async with uow.system():
        history = (await uow.execute(
            f"""select a.id as assignment_id, r.code as role_code, r.name as role_name,
                       a.scope_type::text as scope_type, a.scope_id,
                       coalesce({SCOPE_LABEL_SQL}, 'Unknown scope') as scope_label, a.granted_at, a.expires_at,
                       a.revoked_at, g.full_name as granted_by_name, v.full_name as revoked_by_name
                from public.user_role_assignments a join public.roles r on r.id = a.role_id
                left join public.user_profiles g on g.id = a.granted_by
                left join public.user_profiles v on v.id = a.revoked_by
                where a.user_id = :u order by coalesce(a.revoked_at, a.granted_at) desc limit 100""",
            {"u": user_id})).all()
        activity = (await uow.execute(
            """select l.id, l.occurred_at, l.action, l.resource_type, l.resource_id, x.full_name as actor_name,
                      coalesce(l.actor_user_id = :u, false) as by_this_user
               from public.audit_logs l left join public.user_profiles x on x.id = l.actor_user_id
               where l.actor_user_id = :u or (l.resource_type = 'user' and l.resource_id = :us)
                  or (l.metadata ->> 'user_id') = :us or (l.after_data ->> 'user_id') = :us
               order by l.id desc limit 25""",
            {"u": user_id, "us": str(user_id)})).all()
    assignable = await _assignable(uow) if row.actor_type == "platform_staff" else []
    return UserDetail(
        **_row(row), phone=row.phone, invited_at=row.invited_at, email_confirmed_at=row.email_confirmed_at,
        history=[GrantHistory(**h._mapping) for h in history],
        activity=[ActivityEntry(**a._mapping) for a in activity],
        can_manage=await _can_manage(uow, user_id), assignable_roles=assignable)


@router.post("/users", status_code=201, response_model=UserDetail, summary="Invite a colleague as platform staff")
async def invite_staff(body: StaffInvite, request: Request, principal: CurrentPrincipal, uow: Uow,
                       idempotency_key: IdempotencyKey) -> JSONResponse:
    await require_permission(uow, "users.manage")
    await require_permission(uow, "roles.assign")

    async def handler() -> tuple[int, UserDetail]:
        return 201, await _invite(uow, body)

    return await run_idempotent(uow, request, scope="POST /v1/admin/users", payload=body, handler=handler)


async def _invite(uow: UnitOfWork, body: StaffInvite) -> UserDetail:
    assert uow.principal is not None
    async with uow.system():
        role = (await uow.execute(
            "select id, name from public.roles where code = :c and tenant_id is null and scope_type = 'platform'",
            {"c": body.role_code})).first()
    if role is None:
        raise NotFound(f"Unknown platform role '{body.role_code}'")
    if await _missing(uow, role.id):
        raise Forbidden("You cannot grant permissions you do not hold")

    email = str(body.email).lower()
    async with uow.system():
        existing = (await uow.execute(
            """select u.actor_type::text as actor_type, au.invited_at, au.last_sign_in_at
               from public.user_profiles u join auth.users au on au.id = u.id where u.email = :e""",
            {"e": email})).first()
    # Only a pending invitation (never used) may be re-sent; any other account keeps its identity.
    if existing is not None and not (existing.invited_at and existing.last_sign_in_at is None
                                     and existing.actor_type in ("customer", "platform_staff")):
        raise Conflict("This email address already has an account on the platform", extra={"code": "email_taken"})

    link = await generate_invite_link(email, full_name=body.full_name)
    async with uow.system():
        await uow.execute(
            """update public.user_profiles set actor_type = 'platform_staff', tenant_id = :t, partner_id = null,
                      full_name = coalesce(full_name, :n), status = 'active' where id = :u""",
            {"t": PLATFORM_TENANT, "n": body.full_name, "u": link.user_id})
        await uow.execute(
            """insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id, granted_by)
               values (:u, :r, 'platform', null, :by) on conflict do nothing""",
            {"u": link.user_id, "r": role.id, "by": uow.principal.user_id})
        brand = (await uow.execute("select name from public.tenants where id = :t", {"t": PLATFORM_TENANT})).scalar()
    accept = (f"{get_settings().console_url.rstrip('/')}/auth/accept?token_hash={link.hashed_token}"
              f"&type={link.verification_type}")
    await queue_email(uow, tenant_id=PLATFORM_TENANT, template="staff_invitation", recipient=email,
                      payload={"name": body.full_name, "role": role.name, "link": accept, "team": brand},
                      dedupe_key=f"staff-invite:{link.user_id}:{link.hashed_token[:12]}")
    await audit.record(uow, action="user.invited", resource_type="user", resource_id=link.user_id,
                       tenant_id=PLATFORM_TENANT, after={"user_id": str(link.user_id), "role": body.role_code})
    return await get_user(link.user_id, uow.principal, uow)


async def _set_status(uow: UnitOfWork, user_id: UUID, *, active: bool) -> UserDetail:
    await require_permission(uow, "users.manage")
    assert uow.principal is not None
    if user_id == uow.principal.user_id:
        raise Forbidden("You cannot change your own access")
    row = await _load(uow, user_id)
    if not await _can_manage(uow, user_id):
        raise Forbidden("You cannot manage a user with permissions you do not hold")
    if not active and any(r.code == "super_admin" for r in await _platform_role_ids(uow, user_id)):
        await keep_a_super_admin(uow, excluding=user_id)
    async with uow.system():
        await uow.execute("update public.user_profiles set status = cast(:s as public.record_status) where id = :u",
                          {"s": "active" if active else "suspended", "u": user_id})
    await audit.record(uow, action="user.reactivated" if active else "user.suspended", resource_type="user",
                       resource_id=user_id, tenant_id=row.tenant_id,
                       before={"status": row.status}, after={"status": "active" if active else "suspended"})
    return await get_user(user_id, uow.principal, uow)


async def keep_a_super_admin(uow: UnitOfWork, *, excluding: UUID) -> None:
    async with uow.system():
        others = (await uow.execute(
            """select count(*) from public.user_role_assignments a join public.roles r on r.id = a.role_id
               join public.user_profiles u on u.id = a.user_id
               where r.code = 'super_admin' and r.tenant_id is null and a.scope_type = 'platform'
                 and a.revoked_at is null and (a.expires_at is null or a.expires_at > now())
                 and u.status = 'active' and u.id <> :u""", {"u": excluding})).scalar()
    if not others:
        raise Conflict("The platform must keep at least one active super admin", extra={"code": "last_super_admin"})


@router.post("/users/{user_id}/suspend", response_model=UserDetail, summary="Suspend an account")
async def suspend_user(user_id: UUID, principal: CurrentPrincipal, uow: Uow) -> UserDetail:
    return await _set_status(uow, user_id, active=False)


@router.post("/users/{user_id}/reactivate", response_model=UserDetail, summary="Reactivate an account")
async def reactivate_user(user_id: UUID, principal: CurrentPrincipal, uow: Uow) -> UserDetail:
    return await _set_status(uow, user_id, active=True)


@router.get("/roles", response_model=RoleCatalogue, summary="System roles, their permissions and holders")
async def list_roles(principal: CurrentPrincipal, uow: Uow) -> RoleCatalogue:
    await require_permission(uow, "users.read")
    async with uow.system():
        roles = (await uow.execute(
            """select r.id, r.code, r.name, r.description, r.scope_type::text as scope_type, r.is_system,
                      coalesce((select array_agg(rp.permission_code order by rp.permission_code)
                                from public.role_permissions rp where rp.role_id = r.id), '{}') as permissions,
                      (select count(*) from public.user_role_assignments a where a.role_id = r.id
                         and a.revoked_at is null and (a.expires_at is null or a.expires_at > now()))
                        as active_assignments
               from public.roles r where r.tenant_id is null
               order by array_position(array['platform','tenant','partner','branch','team']::public.scope_type[],
                                       r.scope_type), r.name""")).all()
        perms = (await uow.execute(
            "select code, category, description from public.permissions order by category, code")).all()
    return RoleCatalogue(roles=[RoleOut(**r._mapping) for r in roles],
                         permissions=[PermissionOut(**p._mapping) for p in perms])
