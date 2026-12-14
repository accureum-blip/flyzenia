"""Brand users: administrators and staff of a white-label brand, with roles at that brand's tenant scope."""

from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.supabase_admin import generate_invite_link
from app.modules.notifications.service import queue_email
from app.modules.partners.members import missing_permissions_for_role
from app.modules.whitelabel import brands
from app.modules.whitelabel.schemas import BrandUser, BrandUserInvite

USERS_SQL = """
    select u.id as user_id, u.email::text as email, u.full_name, u.status::text as status, au.last_sign_in_at,
           coalesce(array_agg(r.code order by r.code) filter (where r.code is not null), '{}') as roles
    from public.user_profiles u
    join auth.users au on au.id = u.id
    left join public.user_role_assignments a on a.user_id = u.id and a.scope_type = 'tenant'
                                            and a.scope_id = u.tenant_id and a.revoked_at is null
    left join public.roles r on r.id = a.role_id
    where u.tenant_id = :t and u.actor_type = 'tenant_admin'
"""


def _user(r: Any) -> BrandUser:
    status = "suspended" if r.status != "active" else "invited" if r.last_sign_in_at is None else "active"
    return BrandUser(user_id=r.user_id, email=r.email, full_name=r.full_name, roles=list(r.roles), status=status,
                     last_sign_in_at=r.last_sign_in_at)


async def list_users(uow: UnitOfWork, tenant_id: UUID) -> list[BrandUser]:
    async with uow.system():
        rows = (await uow.execute(USERS_SQL + " group by u.id, au.last_sign_in_at order by u.full_name, u.email",
                                  {"t": tenant_id})).all()
    return [_user(r) for r in rows]


async def _get(uow: UnitOfWork, tenant_id: UUID, user_id: UUID) -> BrandUser:
    async with uow.system():
        row = (await uow.execute(USERS_SQL + " and u.id = :u group by u.id, au.last_sign_in_at",
                                 {"t": tenant_id, "u": user_id})).first()
    if row is None:
        raise NotFound("User not found")
    return _user(row)


async def invite(uow: UnitOfWork, tenant_id: UUID, body: BrandUserInvite, *, as_staff: bool) -> BrandUser:
    """Create the user and role and email a one-time link. Brand admins may only grant what they hold."""
    assert uow.principal is not None
    async with uow.system():
        tenant = (await uow.execute("select id, name, kind::text as kind from public.tenants where id = :t",
                                    {"t": tenant_id})).first()
        if tenant is None:
            raise NotFound("Brand not found")
        if tenant.kind != "white_label":
            raise Conflict("Platform staff are managed under Users & roles")
        role = (await uow.execute(
            "select id, name from public.roles where code = :c and tenant_id is null and scope_type = 'tenant'",
            {"c": body.role_code})).first()
        if role is None:
            raise NotFound(f"Unknown role '{body.role_code}'")
    if not as_staff and await missing_permissions_for_role(uow, role.id, "tenant", tenant_id):
        raise Forbidden("You cannot grant permissions you do not hold")

    email = str(body.email).lower()
    async with uow.system():
        existing = (await uow.execute(
            """select u.actor_type::text as actor_type, au.invited_at, au.last_sign_in_at
               from public.user_profiles u join auth.users au on au.id = u.id where u.email = :e""",
            {"e": email})).first()
    if existing is not None and not (existing.invited_at and existing.last_sign_in_at is None
                                     and existing.actor_type in ("customer", "tenant_admin")):
        raise Conflict("This email address already has an account on the platform", extra={"code": "email_taken"})

    link = await generate_invite_link(email, full_name=body.full_name)
    async with uow.system():
        await uow.execute(
            """update public.user_profiles set actor_type = 'tenant_admin', tenant_id = :t, partner_id = null,
                      full_name = coalesce(full_name, :n), status = 'active' where id = :u""",
            {"t": tenant_id, "n": body.full_name, "u": link.user_id})
        await uow.execute(
            """insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id, granted_by)
               values (:u, :r, 'tenant', :t, :by) on conflict do nothing""",
            {"u": link.user_id, "r": role.id, "t": tenant_id, "by": uow.principal.user_id})
    accept = (f"{await brands.tenant_crm_url(uow, tenant_id)}/auth/accept?token_hash={link.hashed_token}"
              f"&type={link.verification_type}")
    await queue_email(uow, tenant_id=tenant_id, template="tenant_invitation", recipient=email,
                      payload={"name": body.full_name, "brand": tenant.name, "role": role.name, "link": accept},
                      dedupe_key=f"tenant-invite:{tenant_id}:{link.user_id}:{link.hashed_token[:12]}")
    await audit.record(uow, action="tenant.user_invited", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, after={"user_id": str(link.user_id), "role": body.role_code})
    return await _get(uow, tenant_id, link.user_id)


async def set_status(uow: UnitOfWork, tenant_id: UUID, user_id: UUID, *, active: bool, as_staff: bool) -> BrandUser:
    """Suspending takes effect at once (permissions require an active profile) and ends API access at the
    next token check."""
    assert uow.principal is not None
    if user_id == uow.principal.user_id:
        raise Forbidden("You cannot change your own access")
    user = await _get(uow, tenant_id, user_id)
    if not as_staff:
        async with uow.system():
            roles = (await uow.execute(
                """select role_id from public.user_role_assignments where user_id = :u and scope_type = 'tenant'
                     and scope_id = :t and revoked_at is null""", {"u": user_id, "t": tenant_id})).scalars().all()
        for role_id in roles:
            if await missing_permissions_for_role(uow, role_id, "tenant", tenant_id):
                raise Forbidden("You cannot manage a user with permissions you do not hold")
    if not active and "tenant_admin" in user.roles:
        admins = [u for u in await list_users(uow, tenant_id)
                  if "tenant_admin" in u.roles and u.status != "suspended" and u.user_id != user_id]
        if not admins:
            raise Conflict("A brand must keep at least one administrator", extra={"code": "last_admin"})
    async with uow.system():
        await uow.execute("update public.user_profiles set status = cast(:s as public.record_status) where id = :u",
                          {"s": "active" if active else "suspended", "u": user_id})
    await audit.record(uow, action="tenant.user_reactivated" if active else "tenant.user_suspended",
                       resource_type="tenant", resource_id=tenant_id, tenant_id=tenant_id,
                       metadata={"user_id": str(user_id)})
    return await _get(uow, tenant_id, user_id)
