"""Read models for partners. Called inside `uow.system()` after the caller is authorised."""

from typing import Any
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.errors import NotFound
from app.modules.partners.schemas import (
    Address,
    Branch,
    Document,
    Invitation,
    Member,
    MemberRole,
    OnboardingStep,
    PartnerSettings,
    Relationship,
    StaffPartnerProfile,
    Team,
)

PARTNER_COLUMNS = """
    p.id, p.partner_code, p.partner_type::text as partner_type, p.legal_name, p.trading_name,
    p.status::text as status, p.country, p.currency, p.created_via, p.created_at, p.tenant_id,
    p.status_reason, p.approved_at, pr.contact_email::text as contact_email,
    (select r.parent_partner_id from public.b2b_partner_relationships r
      where r.child_partner_id = p.id and r.status = 'active') as parent_partner_id
"""


async def partner_row(uow: UnitOfWork, partner_id: UUID, *, for_update: bool = False) -> Any:
    row = (await uow.execute(
        f"select {PARTNER_COLUMNS} from public.b2b_partners p "
        "left join public.b2b_partner_profiles pr on pr.partner_id = p.id where p.id = :id"
        + (" for update of p" if for_update else ""),
        {"id": partner_id},
    )).first()
    if row is None:
        raise NotFound("Partner not found")
    return row


async def profile(uow: UnitOfWork, partner_id: UUID) -> StaffPartnerProfile:
    row = (await uow.execute(
        """select contact_name, contact_email::text as contact_email, contact_phone, website, address, tax_id,
                  registration_number, iata_number, agreement_reference, agreement_signed_at, risk_rating, notes
           from public.b2b_partner_profiles where partner_id = :id""", {"id": partner_id})).one()
    data = dict(row._mapping)
    data["address"] = Address(**(data["address"] or {}))
    return StaffPartnerProfile(**data)


async def settings(uow: UnitOfWork, partner_id: UUID) -> PartnerSettings:
    row = (await uow.execute(
        """select branches_enabled, teams_enabled, hierarchy_enabled, allowed_products, payment_methods,
                  max_booking_amount, daily_booking_limit, require_mfa, pricing_profile_id
           from public.b2b_partner_settings where partner_id = :id""", {"id": partner_id})).one()
    return PartnerSettings(**row._mapping)


async def branches(uow: UnitOfWork, partner_id: UUID) -> list[Branch]:
    rows = (await uow.execute(
        "select id, name, code, address, status::text as status from public.b2b_branches "
        "where partner_id = :id order by name", {"id": partner_id})).all()
    teams = (await uow.execute(
        "select id, branch_id, name, status::text as status from public.b2b_teams "
        "where partner_id = :id order by name", {"id": partner_id})).all()
    by_branch: dict[UUID, list[Team]] = {}
    for t in teams:
        by_branch.setdefault(t.branch_id, []).append(Team(**t._mapping))
    return [Branch(id=r.id, name=r.name, code=r.code, address=Address(**(r.address or {})), status=r.status,
                   teams=by_branch.get(r.id, [])) for r in rows]


async def member_roles(uow: UnitOfWork, partner_id: UUID, user_id: UUID | None = None) -> dict[UUID, list[MemberRole]]:
    rows = (await uow.execute(
        """
        select a.user_id, a.id as assignment_id, r.code as role_code, r.name as role_name,
               a.scope_type::text as scope_type, a.scope_id,
               coalesce(b.name, t.name, p.legal_name) as scope_name
        from public.user_role_assignments a
        join public.roles r on r.id = a.role_id
        join public.b2b_partner_users m on m.user_id = a.user_id and m.partner_id = :pid
        left join public.b2b_partners p on a.scope_type = 'partner' and p.id = a.scope_id
        left join public.b2b_branches b on a.scope_type = 'branch' and b.id = a.scope_id
        left join public.b2b_teams t on a.scope_type = 'team' and t.id = a.scope_id
        where a.revoked_at is null and a.scope_type in ('partner', 'branch', 'team')
          and app.scope_partner(a.scope_type, a.scope_id) = :pid
          and (cast(:uid as uuid) is null or a.user_id = :uid)
        order by r.code
        """, {"pid": partner_id, "uid": user_id})).all()
    out: dict[UUID, list[MemberRole]] = {}
    for r in rows:
        data = dict(r._mapping)
        out.setdefault(data.pop("user_id"), []).append(MemberRole(**data))
    return out


async def members(uow: UnitOfWork, partner_id: UUID) -> list[Member]:
    rows = (await uow.execute(
        """
        select m.user_id, u.email::text as email, u.full_name, m.job_title, m.status::text as status,
               m.invited_at, m.activated_at
        from public.b2b_partner_users m join public.user_profiles u on u.id = m.user_id
        where m.partner_id = :id order by m.status, u.full_name nulls last, u.email
        """, {"id": partner_id})).all()
    roles = await member_roles(uow, partner_id)
    return [Member(**r._mapping, roles=roles.get(r.user_id, [])) for r in rows]


async def invitations(uow: UnitOfWork, partner_id: UUID) -> list[Invitation]:
    rows = (await uow.execute(
        """select id, user_id, email::text as email, role_code, scope_type::text as scope_type, scope_id, status,
                  created_at, accepted_at, existing_account
           from public.b2b_partner_invitations where partner_id = :id order by created_at desc""",
        {"id": partner_id})).all()
    return [Invitation(**r._mapping) for r in rows]


async def documents(uow: UnitOfWork, partner_id: UUID) -> list[Document]:
    rows = (await uow.execute(
        """select id, doc_type, file_name, content_type, size_bytes, status::text as status, review_note,
                  reviewed_at, created_at, scan_status, scanned_at
           from public.partner_documents where partner_id = :id order by created_at desc""",
        {"id": partner_id})).all()
    return [Document(**r._mapping) for r in rows]


async def relationships(uow: UnitOfWork, partner_id: UUID) -> list[Relationship]:
    rows = (await uow.execute(
        """
        select r.id, r.parent_partner_id, pp.legal_name as parent_name, r.child_partner_id,
               cp.legal_name as child_name, r.relationship_type, r.status::text as status, r.created_at,
               r.account_reference, t.markup_percent as terms_markup_percent,
               t.markup_fixed as terms_markup_fixed, t.per_passenger as terms_per_passenger,
               coalesce(jsonb_array_length(t.overrides), 0) as terms_overrides
        from public.b2b_partner_relationships r
        left join public.b2b_reseller_terms t on t.relationship_id = r.id and t.effective_to is null
        join public.b2b_partners pp on pp.id = r.parent_partner_id
        join public.b2b_partners cp on cp.id = r.child_partner_id
        where r.parent_partner_id = :id or r.child_partner_id = :id
        order by r.created_at
        """, {"id": partner_id})).all()
    return [Relationship(**r._mapping) for r in rows]


async def onboarding(uow: UnitOfWork, partner_id: UUID) -> list[OnboardingStep]:
    row = (await uow.execute(
        """
        select
          exists (select 1 from public.user_role_assignments a join public.roles r on r.id = a.role_id
                  where r.code = 'partner_owner' and a.scope_type = 'partner' and a.scope_id = p.id
                    and a.revoked_at is null) as owner_invited,
          exists (select 1 from public.user_role_assignments a join public.roles r on r.id = a.role_id
                  join public.b2b_partner_users m on m.user_id = a.user_id and m.partner_id = p.id
                  where r.code = 'partner_owner' and a.scope_type = 'partner' and a.scope_id = p.id
                    and a.revoked_at is null and m.status = 'active') as owner_accepted,
          (pr.contact_name <> '' and pr.registration_number is not null
           and coalesce(pr.address ->> 'line1', '') <> '' and coalesce(pr.address ->> 'city', '') <> '')
            as profile_complete,
          exists (select 1 from public.partner_documents d where d.partner_id = p.id) as documents_uploaded,
          (exists (select 1 from public.partner_documents d where d.partner_id = p.id and d.status = 'approved')
           and not exists (select 1 from public.partner_documents d
                           where d.partner_id = p.id and d.status = 'pending')) as documents_approved,
          pr.agreement_reference is not null as agreement_recorded,
          p.status in ('active', 'suspended') or p.approved_at is not null as activated
        from public.b2b_partners p join public.b2b_partner_profiles pr on pr.partner_id = p.id
        where p.id = :id
        """, {"id": partner_id})).one()
    labels = [
        ("owner_invited", "Account owner invited"),
        ("owner_accepted", "Owner accepted the invitation"),
        ("profile_complete", "Company profile complete"),
        ("documents_uploaded", "Verification documents uploaded"),
        ("documents_approved", "Documents approved"),
        ("agreement_recorded", "Agreement recorded"),
        ("activated", "Account activated"),
    ]
    return [OnboardingStep(key=k, label=label, done=bool(getattr(row, k))) for k, label in labels]
