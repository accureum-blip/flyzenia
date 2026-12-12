from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.core.auth import CurrentPrincipal
from app.core.db import Uow
from app.core.errors import NotFound
from app.core.permissions import my_permissions

router = APIRouter(prefix="/v1", tags=["identity"])


class PermissionGrant(BaseModel):
    permission_code: str
    scope_type: str
    scope_id: UUID | None


class MePartner(BaseModel):
    id: UUID
    partner_code: str
    legal_name: str
    partner_type: str
    status: str
    membership_status: str
    require_mfa: bool = Field(description="Partner requires two-factor sign-in for the agent desk")


class Me(BaseModel):
    id: UUID
    email: str | None
    full_name: str | None
    tenant_id: UUID
    tenant_code: str
    actor_type: str
    partner_id: UUID | None
    status: str
    mfa_verified: bool
    is_guest: bool = Field(False, description="Guest-checkout session without a login (anonymous sign-in)")
    permissions: list[PermissionGrant]
    partner: MePartner | None = None


@router.get("/me", response_model=Me, summary="Current user, tenant and effective permissions")
async def get_me(principal: CurrentPrincipal, uow: Uow) -> Me:
    # Runs in user context: RLS must allow a user to read their own profile and tenant.
    row = (
        await uow.execute(
            """
            select u.id, u.email::text as email, u.full_name, u.tenant_id, t.code as tenant_code,
                   u.actor_type::text as actor_type, u.partner_id, u.status::text as status
            from public.user_profiles u
            join public.tenants t on t.id = u.tenant_id
            where u.id = :id
            """,
            {"id": principal.user_id},
        )
    ).first()
    if row is None:
        raise NotFound("Profile not found")
    async with uow.system():
        partner = (
            await uow.execute(
                """
                select p.id, p.partner_code, p.legal_name, p.partner_type::text as partner_type,
                       p.status::text as status, m.status::text as membership_status,
                       coalesce(s.require_mfa, false) as require_mfa
                from public.b2b_partner_users m join public.b2b_partners p on p.id = m.partner_id
                left join public.b2b_partner_settings s on s.partner_id = p.id
                where m.user_id = :id
                """,
                {"id": principal.user_id},
            )
        ).first()
    return Me(
        **row._mapping,
        mfa_verified=principal.aal == "aal2",
        is_guest=principal.is_anonymous,
        permissions=[PermissionGrant(**p) for p in await my_permissions(uow)],
        partner=MePartner(**partner._mapping) if partner else None,
    )
