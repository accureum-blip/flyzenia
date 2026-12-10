"""Who may act on a partner.

* Platform staff act through platform-scope permissions (partners.read / partners.manage / partners.approve).
* Partner members act through partner/branch/team roles, which only count while the
  partner is active and their membership is active (enforced in app.has_permission).
* While a partner is under review, its active owner/admin may still complete onboarding
  (company profile, documents) even though their roles are not yet in force.
"""

from dataclasses import dataclass
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.errors import Forbidden, Unauthenticated
from app.core.permissions import enforce_staff_mfa


@dataclass(frozen=True, slots=True)
class Membership:
    user_id: UUID
    partner_id: UUID
    partner_type: str
    partner_status: str
    partner_code: str
    legal_name: str
    tenant_id: UUID
    status: str  # membership status


async def my_membership(uow: UnitOfWork, *, allow_invited: bool = False) -> Membership:
    if uow.principal is None:
        raise Unauthenticated()
    async with uow.system():
        row = (await uow.execute(
            """
            select m.user_id, m.partner_id, p.partner_type::text as partner_type, p.status::text as partner_status,
                   p.partner_code, p.legal_name, p.tenant_id, m.status::text as status
            from public.b2b_partner_users m join public.b2b_partners p on p.id = m.partner_id
            where m.user_id = :uid
            """, {"uid": uow.principal.user_id})).first()
    if row is None or row.status == "deactivated" or (row.status == "invited" and not allow_invited):
        raise Forbidden("You are not an active member of a partner account", extra={"code": "not_partner_member"})
    return Membership(**row._mapping)


async def holds_onboarding_role(uow: UnitOfWork, m: Membership) -> bool:
    """Owner/admin role assigned (in force or not) for this partner."""
    return bool((await uow.execute(
        """select exists (select 1 from public.user_role_assignments a join public.roles r on r.id = a.role_id
                          where a.user_id = :uid and a.revoked_at is null and a.scope_type = 'partner'
                            and a.scope_id = :pid and r.code in ('partner_owner', 'partner_admin'))""",
        {"uid": m.user_id, "pid": m.partner_id})).scalar())


async def can_manage_profile(uow: UnitOfWork, m: Membership) -> bool:
    if m.status != "active":
        return False
    if m.partner_status == "active":
        return await uow.has_permission("organisation.manage", "partner", m.partner_id)
    if m.partner_status == "under_review":
        async with uow.system():
            return await holds_onboarding_role(uow, m)
    return False


async def require_profile_manager(uow: UnitOfWork, m: Membership) -> None:
    if not await can_manage_profile(uow, m):
        raise Forbidden("You cannot change this partner's profile or documents")


def require_staff_actor(uow: UnitOfWork) -> None:
    if uow.principal is None:
        raise Unauthenticated()
    enforce_staff_mfa(uow)
