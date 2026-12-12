from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.core.permissions import require_permission
from app.modules.admin.schemas import RoleAssignment, RoleAssignmentCreate
from app.modules.admin.users import keep_a_super_admin
from app.modules.partners.roles import check_role_fits

PARTNER_SIDE_SCOPES = ("partner", "branch", "team")

_ASSIGNMENT_COLUMNS = """
    a.id, a.user_id, r.code as role_code, a.scope_type::text as scope_type, a.scope_id,
    a.granted_by, a.granted_at, a.expires_at
"""


async def assign_role(uow: UnitOfWork, data: RoleAssignmentCreate) -> RoleAssignment:
    await require_permission(uow, "roles.assign", data.scope_type, data.scope_id)
    assert uow.principal is not None

    async with uow.system():
        role = (
            await uow.execute(
                "select id, scope_type::text as scope_type from public.roles "
                "where code = :code and tenant_id is null",
                {"code": data.role_code},
            )
        ).first()
        if role is None:
            raise NotFound(f"Unknown role '{data.role_code}'")
        if role.scope_type != data.scope_type:
            raise Unprocessable(f"Role '{data.role_code}' can only be assigned at {role.scope_type} scope")

        target = (
            await uow.execute(
                "select id, tenant_id, actor_type::text as actor_type from public.user_profiles where id = :id",
                {"id": data.user_id},
            )
        ).first()
        if target is None:
            raise NotFound("User not found")
        if data.scope_type == "tenant" and target.tenant_id != data.scope_id:
            raise Unprocessable("User does not belong to that tenant")
        if data.scope_type == "platform" and target.actor_type != "platform_staff":
            raise Unprocessable("Platform roles can only be given to platform staff")
        if data.scope_type in PARTNER_SIDE_SCOPES:
            partner = (await uow.execute(
                """select p.id, p.partner_type::text as partner_type from public.b2b_partners p
                   join public.b2b_partner_users m on m.partner_id = p.id and m.user_id = :uid
                   where p.id = app.scope_partner(cast(:st as public.scope_type), :sid)
                     and m.status <> 'deactivated'""",
                {"uid": data.user_id, "st": data.scope_type, "sid": data.scope_id})).first()
            if partner is None:
                raise Unprocessable("User is not a member of the partner that owns this scope")
            check_role_fits(partner.partner_type, data.role_code)

    # Escalation guard: the grantor must hold every permission of the role at this scope.
    # Staff who assign roles platform-wide (e.g. B2B managers) may hand out partner-side roles.
    if data.scope_type in PARTNER_SIDE_SCOPES and await uow.has_permission("roles.assign"):
        missing: list[str] = []
    else:
        missing = list((
            await uow.execute(
                """
                select rp.permission_code from public.role_permissions rp
                where rp.role_id = :role_id
                  and not app.has_permission(rp.permission_code, cast(:st as public.scope_type), cast(:sid as uuid))
                """,
                {"role_id": role.id, "st": data.scope_type, "sid": str(data.scope_id) if data.scope_id else None},
            )
        ).scalars().all())
    if missing:
        raise Forbidden("You cannot grant permissions you do not hold", extra={"missing_permissions": missing})

    async with uow.system():
        inserted = (
            await uow.execute(
                """
                insert into public.user_role_assignments
                  (user_id, role_id, scope_type, scope_id, granted_by, expires_at)
                values (:user_id, :role_id, cast(:st as public.scope_type), cast(:sid as uuid), :by, :expires_at)
                on conflict do nothing
                returning id
                """,
                {"user_id": data.user_id, "role_id": role.id, "st": data.scope_type,
                 "sid": str(data.scope_id) if data.scope_id else None,
                 "by": uow.principal.user_id, "expires_at": data.expires_at},
            )
        ).first()
        if inserted is None:
            raise Conflict("The user already has this role at this scope")
        assignment = await _get_assignment(uow, inserted.id)

    await audit.record(
        uow, action="role.assigned", resource_type="user", resource_id=data.user_id,
        tenant_id=target.tenant_id, after=assignment.model_dump(mode="json"),
    )
    return assignment


async def revoke_role(uow: UnitOfWork, assignment_id: UUID) -> RoleAssignment:
    async with uow.system():
        existing = await _get_assignment(uow, assignment_id, active_only=True)
    await require_permission(uow, "roles.assign", existing.scope_type, existing.scope_id)
    assert uow.principal is not None
    if existing.user_id == uow.principal.user_id:
        raise Forbidden("You cannot revoke your own role")
    if existing.role_code == "super_admin" and existing.scope_type == "platform":
        await keep_a_super_admin(uow, excluding=existing.user_id)
    if existing.role_code == "partner_owner" and existing.scope_type == "partner":
        await _keep_a_partner_owner(uow, existing.scope_id, excluding=existing.user_id)

    async with uow.system():
        await uow.execute(
            "update public.user_role_assignments set revoked_at = now(), revoked_by = :by where id = :id",
            {"id": assignment_id, "by": uow.principal.user_id},
        )
        tenant_id = (
            await uow.execute("select tenant_id from public.user_profiles where id = :id", {"id": existing.user_id})
        ).scalar()
    await audit.record(
        uow, action="role.revoked", resource_type="user", resource_id=existing.user_id,
        tenant_id=tenant_id, before=existing.model_dump(mode="json"),
    )
    return existing


async def _keep_a_partner_owner(uow: UnitOfWork, partner_id: UUID | None, *, excluding: UUID) -> None:
    async with uow.system():
        others = (await uow.execute(
            """select count(*) from public.user_role_assignments a join public.roles r on r.id = a.role_id
               join public.b2b_partner_users m on m.user_id = a.user_id and m.partner_id = a.scope_id
               where r.code = 'partner_owner' and a.scope_type = 'partner' and a.scope_id = :p
                 and a.revoked_at is null and m.status = 'active' and a.user_id <> :u""",
            {"p": partner_id, "u": excluding})).scalar()
    if not others:
        raise Conflict("A partner must keep at least one active owner", extra={"code": "last_owner"})


async def _get_assignment(uow: UnitOfWork, assignment_id: UUID, *, active_only: bool = False) -> RoleAssignment:
    row = (
        await uow.execute(
            f"select {_ASSIGNMENT_COLUMNS} from public.user_role_assignments a "
            "join public.roles r on r.id = a.role_id where a.id = :id"
            + (" and a.revoked_at is null" if active_only else ""),
            {"id": assignment_id},
        )
    ).first()
    if row is None:
        raise NotFound("Role assignment not found")
    return RoleAssignment(**row._mapping)
