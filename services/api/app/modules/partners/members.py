"""Partner users: invitations, acceptance, deactivation (blueprint §6.2, §8.1 step 9)."""

from typing import Any
from uuid import UUID

from app.core import audit
from app.core.config import get_settings
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.core.permissions import require_permission
from app.core.supabase_admin import generate_invite_link
from app.modules.notifications.service import queue_email
from app.modules.partners import queries
from app.modules.partners.access import Membership, my_membership
from app.modules.partners.roles import ACTOR_TYPE, check_role_fits
from app.modules.partners.schemas import Invitation, InvitationCreate, Member

PARTNER_SIDE_SCOPES = ("partner", "branch", "team")


async def missing_permissions_for_role(uow: UnitOfWork, role_id: UUID, scope_type: str, scope_id: UUID) -> list[str]:
    """Permissions of the role the caller does not hold at the scope (escalation guard)."""
    return list((await uow.execute(
        """select rp.permission_code from public.role_permissions rp where rp.role_id = :rid
             and not app.has_permission(rp.permission_code, cast(:st as public.scope_type), cast(:sid as uuid))""",
        {"rid": role_id, "st": scope_type, "sid": str(scope_id)})).scalars().all())


async def _resolve_scope(uow: UnitOfWork, partner: Any,
                         data: InvitationCreate) -> tuple[UUID, UUID | None, UUID | None]:
    """Return (scope_id, home_branch_id, home_team_id) after checking the scope belongs to the partner."""
    if data.scope_type == "partner":
        return partner.id, None, None
    settings = await queries.settings(uow, partner.id)
    if data.scope_type == "branch":
        if not settings.branches_enabled:
            raise Unprocessable("Branches are not enabled for this partner")
        branch = (await uow.execute(
            "select id from public.b2b_branches where id = :id and partner_id = :pid and status = 'active'",
            {"id": data.scope_id, "pid": partner.id})).first()
        if branch is None:
            raise NotFound("Branch not found")
        return branch.id, branch.id, None
    if not settings.teams_enabled:
        raise Unprocessable("Teams are not enabled for this partner")
    team = (await uow.execute(
        "select id, branch_id from public.b2b_teams where id = :id and partner_id = :pid and status = 'active'",
        {"id": data.scope_id, "pid": partner.id})).first()
    if team is None:
        raise NotFound("Team not found")
    return team.id, team.branch_id, team.id


async def invite(uow: UnitOfWork, partner_id: UUID, data: InvitationCreate, *, as_staff: bool) -> Invitation:
    """Create the user (via Supabase Auth), membership, role and invitation, and email a one-time link.

    as_staff: caller holds partners.manage (checked by the caller); otherwise the caller must hold
    users.manage on the partner and every permission of the role at the target scope.
    """
    assert uow.principal is not None
    async with uow.system():
        partner = await queries.partner_row(uow, partner_id)
        if partner.status in ("rejected", "closed"):
            raise Conflict(f"Cannot invite users to a {partner.status} partner")
        check_role_fits(partner.partner_type, data.role_code)
        role = (await uow.execute(
            "select id, name, scope_type::text as scope_type from public.roles where code = :c and tenant_id is null",
            {"c": data.role_code})).first()
        if role is None:
            raise NotFound(f"Unknown role '{data.role_code}'")
        if role.scope_type != data.scope_type:
            raise Unprocessable(f"Role '{data.role_code}' can only be assigned at {role.scope_type} scope")
        scope_id, home_branch, home_team = await _resolve_scope(uow, partner, data)

    if not as_staff:
        await require_permission(uow, "users.manage", "partner", partner_id)
        missing = await missing_permissions_for_role(uow, role.id, data.scope_type, scope_id)
        if missing:
            raise Forbidden("You cannot grant permissions you do not hold", extra={"missing_permissions": missing})

    email = str(data.email).lower()
    async with uow.system():
        existing = (await uow.execute(
            """select u.id, u.actor_type::text as actor_type, m.status::text as membership,
                      au.invited_at, au.last_sign_in_at
               from public.user_profiles u join auth.users au on au.id = u.id
               left join public.b2b_partner_users m on m.user_id = u.id
               where u.email = :e""", {"e": email})).first()
    if existing is not None:
        if existing.membership is not None:
            raise Conflict("This person is already a member of a partner account")
        if existing.actor_type != "customer":
            raise Conflict("This email address already has an account on the platform")

    # An invite created by an earlier attempt that never completed is re-used. Anyone else who already
    # has a (customer) account keeps it: they sign in with their own password and accept, and only then
    # does the account become a partner user (blueprint §6.2 - consent before linking).
    linking = existing is not None and not (existing.invited_at and existing.last_sign_in_at is None)
    if linking and existing is not None:
        user_id: UUID = existing.id
        link = None
    else:
        link = await generate_invite_link(email, full_name=data.full_name)
        user_id = link.user_id

    async with uow.system():
        if not linking:
            await uow.execute(
                """update public.user_profiles set actor_type = cast(:at as public.actor_type), partner_id = :pid,
                          tenant_id = :tid, full_name = coalesce(full_name, :name) where id = :uid""",
                {"at": ACTOR_TYPE[partner.partner_type], "pid": partner_id, "tid": partner.tenant_id,
                 "name": data.full_name, "uid": user_id})
        await uow.execute(
            """insert into public.b2b_partner_users (partner_id, user_id, job_title, status, invited_by)
               values (:pid, :uid, :job, 'invited', :by)""",
            {"pid": partner_id, "uid": user_id, "job": data.job_title, "by": uow.principal.user_id})
        await uow.execute(
            """insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id, granted_by)
               values (:uid, :rid, cast(:st as public.scope_type), :sid, :by) on conflict do nothing""",
            {"uid": user_id, "rid": role.id, "st": data.scope_type, "sid": scope_id, "by": uow.principal.user_id})
        if home_branch or home_team:
            await uow.execute(
                "insert into public.b2b_user_assignments (user_id, branch_id, team_id) values (:uid, :b, :t)",
                {"uid": user_id, "b": home_branch, "t": home_team})
        inv_id = (await uow.execute(
            """insert into public.b2b_partner_invitations
                 (partner_id, user_id, email, role_code, scope_type, scope_id, invited_by)
               values (:pid, :uid, :e, :rc, cast(:st as public.scope_type), :sid, :by) returning id""",
            {"pid": partner_id, "uid": user_id, "e": email, "rc": data.role_code, "st": data.scope_type,
             "sid": scope_id, "by": uow.principal.user_id})).scalar_one()
        if linking:
            await uow.execute("update public.b2b_partner_invitations set existing_account = true where id = :id",
                              {"id": inv_id})

    await _send_invitation_email(uow, partner, inv_id, email, data.full_name, role.name,
                                 link.hashed_token if link else None, link.verification_type if link else None,
                                 attempt="0")
    invitation = await _get_invitation(uow, inv_id)
    await audit.record(uow, action="partner.user_invited", resource_type="partner", resource_id=partner_id,
                       tenant_id=partner.tenant_id,
                       after={"user_id": str(user_id), "role": data.role_code, "scope_type": data.scope_type,
                              "scope_id": str(scope_id), "existing_account": linking})
    return invitation


async def _send_invitation_email(uow: UnitOfWork, partner: Any, invitation_id: UUID, email: str, name: str | None,
                                 role_name: str, token_hash: str | None, verification_type: str | None, *,
                                 attempt: str) -> None:
    """New users get a one-time sign-in link; people with an account sign in as usual and accept on /join."""
    console = get_settings().console_url.rstrip("/")
    if token_hash:
        link, template = f"{console}/auth/accept?token_hash={token_hash}&type={verification_type}", "partner_invitation"
    else:
        link, template = f"{console}/join", "partner_invitation_existing"
    inviter = uow.principal.email if uow.principal and uow.principal.email else "The Flyzenia team"
    await queue_email(uow, tenant_id=partner.tenant_id, template=template, recipient=email,
                      payload={"name": name or email, "partner": partner.legal_name, "role": role_name,
                               "inviter": inviter, "link": link},
                      dedupe_key=f"partner-invite:{invitation_id}:{attempt}")


async def _get_invitation(uow: UnitOfWork, invitation_id: UUID) -> Invitation:
    async with uow.system():
        row = (await uow.execute(
            """select id, user_id, email::text as email, role_code, scope_type::text as scope_type, scope_id, status,
                      created_at, accepted_at, existing_account from public.b2b_partner_invitations where id = :id""",
            {"id": invitation_id})).first()
    if row is None:
        raise NotFound("Invitation not found")
    return Invitation(**row._mapping)


async def _invitation_for_partner(uow: UnitOfWork, partner_id: UUID, invitation_id: UUID) -> Any:
    async with uow.system():
        row = (await uow.execute(
            """select i.*, i.email::text as email_text, r.name as role_name, u.full_name
               from public.b2b_partner_invitations i
               join public.roles r on r.code = i.role_code and r.tenant_id is null
               join public.user_profiles u on u.id = i.user_id
               where i.id = :id and i.partner_id = :pid""", {"id": invitation_id, "pid": partner_id})).first()
    if row is None:
        raise NotFound("Invitation not found")
    return row


async def resend(uow: UnitOfWork, partner_id: UUID, invitation_id: UUID, *, as_staff: bool) -> Invitation:
    if not as_staff:
        await require_permission(uow, "users.manage", "partner", partner_id)
    inv = await _invitation_for_partner(uow, partner_id, invitation_id)
    if inv.status != "pending":
        raise Conflict(f"The invitation is {inv.status}")
    async with uow.system():
        partner = await queries.partner_row(uow, partner_id)
        attempts = (await uow.execute(
            "select count(*) from public.notifications_outbox where dedupe_key like :k",
            {"k": f"partner-invite:{invitation_id}:%"})).scalar_one()
    if attempts >= 5:
        raise Conflict("This invitation has been sent too many times; revoke it and invite again")
    if inv.existing_account:
        token_hash = verification_type = None
    else:
        link = await generate_invite_link(inv.email_text, full_name=inv.full_name)
        if link.user_id != inv.user_id:
            raise Conflict("The invited account has changed; revoke and invite again")
        token_hash, verification_type = link.hashed_token, link.verification_type
    await _send_invitation_email(uow, partner, inv.id, inv.email_text, inv.full_name, inv.role_name,
                                 token_hash, verification_type, attempt=str(attempts))
    await audit.record(uow, action="partner.invitation_resent", resource_type="partner", resource_id=partner_id,
                       tenant_id=partner.tenant_id, metadata={"invitation_id": str(invitation_id)})
    return await _get_invitation(uow, invitation_id)


async def _withdraw(uow: UnitOfWork, inv: Any, *, revoked_by: UUID | None) -> None:
    """Undo a pending invitation's membership and roles (inside uow.system()).

    An invited existing account goes back to being exactly what it was (its membership row is removed so it
    can be invited again); a brand-new invitee keeps a deactivated membership, as before.
    """
    if inv.existing_account:
        await uow.execute("delete from public.b2b_user_assignments where user_id = :uid", {"uid": inv.user_id})
        await uow.execute(
            "delete from public.b2b_partner_users where user_id = :uid and partner_id = :pid and status = 'invited'",
            {"uid": inv.user_id, "pid": inv.partner_id})
    else:
        await uow.execute(
            """update public.b2b_partner_users set status = 'deactivated', deactivated_at = now()
               where user_id = :uid and partner_id = :pid and status = 'invited'""",
            {"uid": inv.user_id, "pid": inv.partner_id})
    await uow.execute(
        """update public.user_role_assignments set revoked_at = now(), revoked_by = :by
           where user_id = :uid and revoked_at is null and scope_type in ('partner', 'branch', 'team')""",
        {"uid": inv.user_id, "by": revoked_by})


async def revoke(uow: UnitOfWork, partner_id: UUID, invitation_id: UUID, *, as_staff: bool) -> Invitation:
    if not as_staff:
        await require_permission(uow, "users.manage", "partner", partner_id)
    inv = await _invitation_for_partner(uow, partner_id, invitation_id)
    if inv.status != "pending":
        raise Conflict(f"The invitation is {inv.status}")
    async with uow.system():
        partner = await queries.partner_row(uow, partner_id)
        await uow.execute("update public.b2b_partner_invitations set status = 'revoked' where id = :id",
                          {"id": invitation_id})
        await _withdraw(uow, inv, revoked_by=uow.principal.user_id if uow.principal else None)
    await audit.record(uow, action="partner.invitation_revoked", resource_type="partner", resource_id=partner_id,
                       tenant_id=partner.tenant_id, metadata={"invitation_id": str(invitation_id)})
    return await _get_invitation(uow, invitation_id)


async def accept(uow: UnitOfWork) -> Membership:
    """The signed-in invitee accepts: membership becomes active. Safe to repeat."""
    m = await my_membership(uow, allow_invited=True)
    if m.partner_status in ("rejected", "closed"):
        raise Forbidden(f"This partner account is {m.partner_status}")
    if m.status == "invited":
        async with uow.system():
            await uow.execute(
                "update public.b2b_partner_users set status = 'active', activated_at = now() where user_id = :uid",
                {"uid": m.user_id})
            # A linked existing (customer) account becomes a partner user now, with their consent.
            # Their sign-in, password and past bookings stay as they are; a fresh session carries the new claims.
            await uow.execute(
                """update public.user_profiles set actor_type = cast(:at as public.actor_type), partner_id = :pid,
                          tenant_id = :tid where id = :uid and actor_type = 'customer'""",
                {"at": ACTOR_TYPE[m.partner_type], "pid": m.partner_id, "tid": m.tenant_id, "uid": m.user_id})
            await uow.execute(
                """update public.b2b_partner_invitations set status = 'accepted', accepted_at = now()
                   where user_id = :uid and status = 'pending'""", {"uid": m.user_id})
        await audit.record(uow, action="partner.invitation_accepted", resource_type="partner",
                           resource_id=m.partner_id, tenant_id=m.tenant_id)
    return await my_membership(uow)


async def decline(uow: UnitOfWork) -> None:
    """The signed-in invitee turns a pending invitation down; their own account is left untouched."""
    m = await my_membership(uow, allow_invited=True)
    if m.status != "invited":
        raise Conflict("You have no pending invitation")
    async with uow.system():
        inv = (await uow.execute(
            """select * from public.b2b_partner_invitations where user_id = :uid and partner_id = :pid
                 and status = 'pending' order by created_at desc limit 1""",
            {"uid": m.user_id, "pid": m.partner_id})).first()
        if inv is None:
            raise Conflict("You have no pending invitation")
        await uow.execute("update public.b2b_partner_invitations set status = 'declined' where id = :id",
                          {"id": inv.id})
        await _withdraw(uow, inv, revoked_by=m.user_id)
    await audit.record(uow, action="partner.invitation_declined", resource_type="partner",
                       resource_id=m.partner_id, tenant_id=m.tenant_id, metadata={"invitation_id": str(inv.id)})


async def _active_owner_count(uow: UnitOfWork, partner_id: UUID, excluding: UUID) -> int:
    return int((await uow.execute(
        """select count(distinct a.user_id) from public.user_role_assignments a
           join public.roles r on r.id = a.role_id
           join public.b2b_partner_users m on m.user_id = a.user_id and m.partner_id = :pid and m.status = 'active'
           where r.code = 'partner_owner' and a.scope_type = 'partner' and a.scope_id = :pid
             and a.revoked_at is null and a.user_id <> :uid""",
        {"pid": partner_id, "uid": excluding})).scalar_one())


async def set_member_status(uow: UnitOfWork, partner_id: UUID, user_id: UUID, *, active: bool,
                            as_staff: bool) -> Member:
    assert uow.principal is not None
    if not as_staff:
        await require_permission(uow, "users.manage", "partner", partner_id)
    if user_id == uow.principal.user_id:
        raise Forbidden("You cannot change your own membership")
    async with uow.system():
        partner = await queries.partner_row(uow, partner_id)
        member = (await uow.execute(
            "select status::text as status from public.b2b_partner_users where user_id = :uid and partner_id = :pid",
            {"uid": user_id, "pid": partner_id})).first()
        if member is None:
            raise NotFound("Member not found")
        target_roles = (await uow.execute(
            """select a.role_id, a.scope_type::text as scope_type, a.scope_id from public.user_role_assignments a
               where a.user_id = :uid and a.revoked_at is null""", {"uid": user_id})).all()
    if not as_staff:
        # Cannot switch off (or on) someone more powerful than yourself.
        for r in target_roles:
            if await missing_permissions_for_role(uow, r.role_id, r.scope_type, r.scope_id):
                raise Forbidden("You cannot manage a user with permissions you do not hold")

    if active:
        if member.status != "deactivated":
            raise Conflict(f"The member is {member.status}")
        new_status, action = "active", "partner.user_reactivated"
    else:
        if member.status != "active":
            raise Conflict(f"The member is {member.status}")
        async with uow.system():
            if await _active_owner_count(uow, partner_id, user_id) == 0 and await _is_owner(uow, partner_id, user_id):
                raise Conflict("A partner must keep at least one active owner")
        new_status, action = "deactivated", "partner.user_deactivated"

    async with uow.system():
        await uow.execute(
            """update public.b2b_partner_users set status = cast(:s as public.membership_status),
                      deactivated_at = case when :s = 'deactivated' then now() end
               where user_id = :uid""", {"s": new_status, "uid": user_id})
        members = await queries.members(uow, partner_id)
    await audit.record(uow, action=action, resource_type="partner", resource_id=partner_id,
                       tenant_id=partner.tenant_id, metadata={"user_id": str(user_id)})
    return next(m for m in members if m.user_id == user_id)


async def _is_owner(uow: UnitOfWork, partner_id: UUID, user_id: UUID) -> bool:
    return bool((await uow.execute(
        """select exists (select 1 from public.user_role_assignments a join public.roles r on r.id = a.role_id
                          where a.user_id = :uid and r.code = 'partner_owner' and a.scope_type = 'partner'
                            and a.scope_id = :pid and a.revoked_at is null)""",
        {"uid": user_id, "pid": partner_id})).scalar())
