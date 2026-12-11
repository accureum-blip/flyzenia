"""Partner accounts: applications, staff creation, lifecycle, settings, hierarchy (blueprint §5, §8.1)."""

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.core import audit
from app.core.config import get_settings
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.permissions import require_permission
from app.modules.notifications.service import queue_email
from app.modules.partners import members, queries
from app.modules.partners.access import Membership, can_manage_profile, require_profile_manager
from app.modules.partners.schemas import (
    InvitationCreate,
    MyPartner,
    PartnerApplication,
    PartnerCreate,
    PartnerDetail,
    PartnerProfile,
    PartnerProfileUpdate,
    PartnerSettings,
    PartnerSettingsUpdate,
    PartnerSummary,
    PartnerUpdate,
    Relationship,
    RelationshipCreate,
    TransitionRequest,
)

# action -> (from statuses, to status, permission)
TRANSITIONS: dict[str, tuple[tuple[str, ...], str, str]] = {
    "start_review": (("applied",), "under_review", "partners.manage"),
    "activate": (("under_review",), "active", "partners.approve"),
    "reject": (("applied", "under_review"), "rejected", "partners.approve"),
    "suspend": (("active",), "suspended", "partners.approve"),
    "reinstate": (("suspended",), "active", "partners.approve"),
    "close": (("applied", "under_review", "active", "suspended"), "closed", "partners.approve"),
}
REASON_REQUIRED = {"reject", "suspend", "close"}

# relationship type -> (allowed parent types, required child type)
RELATIONSHIP_RULES: dict[str, tuple[tuple[str, ...], str]] = {
    "sub_agent": (("agency", "wholesaler"), "agency"),
    "sub_reseller": (("wholesaler",), "wholesaler"),
    "corporate_client": (("agency", "wholesaler"), "corporate"),
}


# ------------------------------------------------------------- creation --
async def _insert_partner(uow: UnitOfWork, data: PartnerApplication, *, created_via: str,
                          created_by: UUID | None, notes: str | None) -> UUID:
    partner_id: UUID = (await uow.execute(
        """insert into public.b2b_partners (partner_type, legal_name, trading_name, country, currency, created_via,
                                            created_by)
           values (cast(:t as public.partner_type), :ln, :tn, :c, :cur, :via, :by) returning id""",
        {"t": data.partner_type, "ln": data.legal_name, "tn": data.trading_name, "c": data.country,
         "cur": data.currency, "via": created_via, "by": created_by})).scalar_one()
    await uow.execute(
        """insert into public.b2b_partner_profiles (partner_id, contact_name, contact_email, contact_phone, website,
                                                    address, registration_number, iata_number, notes)
           values (:id, :cn, :ce, :cp, :w, cast(:a as jsonb), :rn, :iata, :notes)""",
        {"id": partner_id, "cn": data.contact_name, "ce": str(data.contact_email).lower(), "cp": data.contact_phone,
         "w": data.website, "a": data.address.model_dump_json(), "rn": data.registration_number,
         "iata": data.iata_number, "notes": notes})
    await uow.execute("insert into public.b2b_partner_settings (partner_id) values (:id)", {"id": partner_id})
    await uow.execute("insert into public.b2b_organisations (partner_id, name) values (:id, :n)",
                      {"id": partner_id, "n": data.trading_name or data.legal_name})
    return partner_id


async def submit_application(uow: UnitOfWork, data: PartnerApplication) -> None:
    """Public application. Always answers the same way, so it cannot be used to probe who applied."""
    email = str(data.contact_email).lower()
    async with uow.system():
        open_application = (await uow.execute(
            """select 1 from public.b2b_partners p join public.b2b_partner_profiles pr on pr.partner_id = p.id
               where pr.contact_email = :e and p.status in ('applied', 'under_review')""", {"e": email})).first()
        if open_application:
            return
        notes = f"Applicant message: {data.message}" if data.message else None
        partner_id = await _insert_partner(uow, data, created_via="application", created_by=None, notes=notes)
        partner = await queries.partner_row(uow, partner_id)
    await queue_email(uow, tenant_id=partner.tenant_id, template="partner_application_received", recipient=email,
                      payload={"name": data.contact_name, "legal_name": data.legal_name},
                      dedupe_key=f"partner-application:{partner_id}")
    await audit.record(uow, action="partner.applied", resource_type="partner", resource_id=partner_id,
                       tenant_id=partner.tenant_id, actor_type="anonymous",
                       after={"partner_code": partner.partner_code, "partner_type": data.partner_type})


async def create_partner(uow: UnitOfWork, data: PartnerCreate) -> PartnerDetail:
    await require_permission(uow, "partners.manage")
    assert uow.principal is not None
    async with uow.system():
        partner_id = await _insert_partner(uow, data, created_via="invitation", created_by=uow.principal.user_id,
                                           notes=data.message)
        partner = await queries.partner_row(uow, partner_id)
    await audit.record(uow, action="partner.created", resource_type="partner", resource_id=partner_id,
                       tenant_id=partner.tenant_id,
                       after={"partner_code": partner.partner_code, "partner_type": data.partner_type})
    if data.invite_owner:
        await transition(uow, partner_id, TransitionRequest(action="start_review", reason=None))
    return await detail(uow, partner_id)


# -------------------------------------------------------------- reading --
async def list_partners(uow: UnitOfWork, *, status: str | None, partner_type: str | None, q: str | None,
                        limit: int, offset: int) -> list[PartnerSummary]:
    await require_permission(uow, "partners.read")
    rows = await uow.execute(
        f"""select {queries.PARTNER_COLUMNS}
            from public.b2b_partners p left join public.b2b_partner_profiles pr on pr.partner_id = p.id
            where (cast(:s as text) is null or p.status::text = :s)
              and (cast(:t as text) is null or p.partner_type::text = :t)
              and (cast(:q as text) is null or p.legal_name ilike :like or p.trading_name ilike :like
                   or p.partner_code ilike :like or pr.contact_email::text ilike :like)
            order by p.created_at desc limit :limit offset :offset""",
        {"s": status, "t": partner_type, "q": q, "like": f"%{q}%" if q else None, "limit": limit, "offset": offset})
    return [PartnerSummary(**r._mapping) for r in rows]


async def detail(uow: UnitOfWork, partner_id: UUID) -> PartnerDetail:
    await require_permission(uow, "partners.read")
    async with uow.system():
        row = await queries.partner_row(uow, partner_id)
        return PartnerDetail(
            **row._mapping,
            profile=await queries.profile(uow, partner_id),
            settings=await queries.settings(uow, partner_id),
            branches=await queries.branches(uow, partner_id),
            members=await queries.members(uow, partner_id),
            invitations=await queries.invitations(uow, partner_id),
            documents=await queries.documents(uow, partner_id),
            relationships=await queries.relationships(uow, partner_id),
            onboarding=await queries.onboarding(uow, partner_id),
        )


async def my_partner(uow: UnitOfWork, m: Membership) -> MyPartner:
    can_profile = await can_manage_profile(uow, m)
    can_org = m.status == "active" and await uow.has_permission("organisation.manage", "partner", m.partner_id)
    can_users = m.status == "active" and await uow.has_permission("users.manage", "partner", m.partner_id)
    async with uow.system():
        row = await queries.partner_row(uow, m.partner_id)
        staff_profile = await queries.profile(uow, m.partner_id)
        roles = await queries.member_roles(uow, m.partner_id, m.user_id)
        return MyPartner(
            **row._mapping,
            profile=PartnerProfile(**staff_profile.model_dump(exclude={"risk_rating", "notes"})),
            settings=await queries.settings(uow, m.partner_id),
            membership_status=m.status,  # type: ignore[arg-type]
            my_roles=roles.get(m.user_id, []),
            onboarding=await queries.onboarding(uow, m.partner_id),
            can_manage_profile=can_profile,
            can_manage_organisation=can_org,
            can_manage_users=can_users,
        )


# ------------------------------------------------------------- updating --
_PARTNER_FIELDS = {"legal_name", "trading_name", "country", "currency"}


async def _apply_update(uow: UnitOfWork, partner_id: UUID, changes: dict[str, Any]) -> tuple[dict, dict]:
    """Write partner/profile column changes; return (before, after) of the changed fields."""
    if "contact_email" in changes and changes["contact_email"] is not None:
        changes["contact_email"] = str(changes["contact_email"]).lower()
    if "address" in changes and changes["address"] is not None:
        changes["address"] = json.dumps(changes["address"])
    partner_changes = {k: v for k, v in changes.items() if k in _PARTNER_FIELDS}
    profile_changes = {k: v for k, v in changes.items() if k not in _PARTNER_FIELDS}
    before = await queries.profile(uow, partner_id)
    row = await queries.partner_row(uow, partner_id, for_update=True)
    before_data = {k: (getattr(row, k) if k in _PARTNER_FIELDS else getattr(before, k)) for k in changes}
    if "address" in before_data:
        before_data["address"] = before.address.model_dump()
    if partner_changes:
        sets = ", ".join(f"{k} = :{k}" for k in partner_changes)
        await uow.execute(f"update public.b2b_partners set {sets} where id = :id",
                          {**partner_changes, "id": partner_id})
    if profile_changes:
        sets = ", ".join(f"{k} = cast(:{k} as jsonb)" if k == "address" else f"{k} = :{k}" for k in profile_changes)
        await uow.execute(f"update public.b2b_partner_profiles set {sets} where partner_id = :id",
                          {**profile_changes, "id": partner_id})
    return before_data, changes


async def update_partner(uow: UnitOfWork, partner_id: UUID, data: PartnerUpdate) -> PartnerDetail:
    await require_permission(uow, "partners.manage")
    changes = data.model_dump(exclude_unset=True)
    for required in ("legal_name", "country", "currency", "contact_name", "contact_email"):
        if required in changes and changes[required] is None:
            raise Unprocessable(f"{required} cannot be cleared")
    async with uow.system():
        partner = await queries.partner_row(uow, partner_id)
        before, after = await _apply_update(uow, partner_id, changes)
    await audit.record(uow, action="partner.updated", resource_type="partner", resource_id=partner_id,
                       tenant_id=partner.tenant_id, before=before, after=after)
    return await detail(uow, partner_id)


async def update_my_profile(uow: UnitOfWork, m: Membership, data: PartnerProfileUpdate) -> MyPartner:
    await require_profile_manager(uow, m)
    changes = data.model_dump(exclude_unset=True)
    for required in ("contact_name", "contact_email"):
        if required in changes and changes[required] is None:
            raise Unprocessable(f"{required} cannot be cleared")
    async with uow.system():
        before, after = await _apply_update(uow, m.partner_id, changes)
    await audit.record(uow, action="partner.profile_updated", resource_type="partner", resource_id=m.partner_id,
                       tenant_id=m.tenant_id, before=before, after=after)
    return await my_partner(uow, m)


async def update_settings(uow: UnitOfWork, partner_id: UUID, data: PartnerSettingsUpdate) -> PartnerSettings:
    await require_permission(uow, "partners.manage")
    assert uow.principal is not None
    async with uow.system():
        partner = await queries.partner_row(uow, partner_id)
        before = await queries.settings(uow, partner_id)
        if before.branches_enabled and not data.branches_enabled and (await uow.execute(
                "select 1 from public.b2b_branches where partner_id = :id and status = 'active' limit 1",
                {"id": partner_id})).first():
            raise Conflict("Close the partner's branches before disabling branches")
        if before.teams_enabled and not data.teams_enabled and (await uow.execute(
                "select 1 from public.b2b_teams where partner_id = :id and status = 'active' limit 1",
                {"id": partner_id})).first():
            raise Conflict("Close the partner's teams before disabling teams")
        if before.hierarchy_enabled and not data.hierarchy_enabled and (await uow.execute(
                "select 1 from public.b2b_partner_relationships where parent_partner_id = :id and status = 'active'",
                {"id": partner_id})).first():
            raise Conflict("Remove the partner's downstream partners before disabling hierarchy")
        await uow.execute(
            """update public.b2b_partner_settings
                  set branches_enabled = :be, teams_enabled = :te, hierarchy_enabled = :he, allowed_products = :ap,
                      payment_methods = :pm, max_booking_amount = :mba, daily_booking_limit = :dbl,
                      require_mfa = :mfa, updated_by = :by
                where partner_id = :id""",
            {"be": data.branches_enabled, "te": data.teams_enabled, "he": data.hierarchy_enabled,
             "ap": data.allowed_products, "pm": data.payment_methods, "mba": data.max_booking_amount,
             "dbl": data.daily_booking_limit, "mfa": data.require_mfa, "by": uow.principal.user_id, "id": partner_id})
        after = await queries.settings(uow, partner_id)
    await audit.record(uow, action="partner.settings_updated", resource_type="partner", resource_id=partner_id,
                       tenant_id=partner.tenant_id, before=before.model_dump(mode="json"),
                       after=after.model_dump(mode="json"))
    return after


# ------------------------------------------------------------ lifecycle --
async def transition(uow: UnitOfWork, partner_id: UUID, req: TransitionRequest) -> PartnerDetail:
    allowed_from, target, permission = TRANSITIONS[req.action]
    await require_permission(uow, permission)
    assert uow.principal is not None
    reason = (req.reason or "").strip() or None
    if req.action in REASON_REQUIRED and not reason:
        raise Unprocessable(f"A reason is required to {req.action} a partner")

    async with uow.system():
        partner = await queries.partner_row(uow, partner_id, for_update=True)
        if partner.status not in allowed_from:
            raise Conflict(f"Cannot {req.action.replace('_', ' ')} a partner that is {partner.status}",
                           extra={"code": "invalid_transition"})
        profile = await queries.profile(uow, partner_id)
        if req.action == "activate":
            await _check_ready_to_activate(uow, partner_id, profile.agreement_reference)
        await uow.execute(
            """update public.b2b_partners set status = cast(:s as public.partner_status), status_reason = :r,
                      approved_at = case when :s = 'active' and approved_at is null then now() else approved_at end,
                      approved_by = case when :s = 'active' and approved_by is null then :by else approved_by end
               where id = :id""",
            {"s": target, "r": reason, "by": uow.principal.user_id, "id": partner_id})

    if req.action == "start_review":
        # Invite the contact as account owner so they can complete onboarding.
        await members.invite(uow, partner_id, InvitationCreate(
            email=profile.contact_email, full_name=profile.contact_name, role_code="partner_owner",
            scope_type="partner", scope_id=None, job_title=None), as_staff=True)
    else:
        template = {"activate": "partner_activated", "reinstate": "partner_activated", "reject": "partner_rejected",
                    "suspend": "partner_suspended", "close": "partner_closed"}[req.action]
        await queue_email(uow, tenant_id=partner.tenant_id, template=template, recipient=profile.contact_email,
                          payload={"name": profile.contact_name, "partner": partner.legal_name,
                                   "partner_code": partner.partner_code, "reason": reason or "",
                                   "link": get_settings().console_url},
                          dedupe_key=f"partner-status:{partner_id}:{target}:{uow.principal.user_id}:{_now_key()}")

    await audit.record(uow, action=f"partner.{req.action}", resource_type="partner", resource_id=partner_id,
                       tenant_id=partner.tenant_id, before={"status": partner.status},
                       after={"status": target, "reason": reason})
    return await detail(uow, partner_id)


def _now_key() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")


async def _check_ready_to_activate(uow: UnitOfWork, partner_id: UUID, agreement_reference: str | None) -> None:
    steps = {s.key: s.done for s in await queries.onboarding(uow, partner_id)}
    problems = []
    if not agreement_reference:
        problems.append("Record the partner agreement reference")
    if not steps["documents_approved"]:
        problems.append("Approve at least one document and review every pending document")
    if not steps["owner_accepted"]:
        problems.append("The account owner must accept their invitation")
    if problems:
        raise Conflict("The partner is not ready to activate", extra={"code": "not_ready", "problems": problems})


# ------------------------------------------------------------ hierarchy --
async def add_relationship(uow: UnitOfWork, parent_id: UUID, data: RelationshipCreate) -> Relationship:
    await require_permission(uow, "partners.manage")
    assert uow.principal is not None
    async with uow.system():
        parent = await queries.partner_row(uow, parent_id)
        child = await queries.partner_row(uow, data.child_partner_id)
        if not (await queries.settings(uow, parent_id)).hierarchy_enabled:
            raise Unprocessable("Enable hierarchy in the parent partner's settings first")
        parents_allowed, child_type = RELATIONSHIP_RULES[data.relationship_type]
        if parent.partner_type not in parents_allowed or child.partner_type != child_type:
            raise Unprocessable(f"A {data.relationship_type.replace('_', ' ')} must be a {child_type} under a "
                                f"{' or '.join(parents_allowed)} partner")
        for p in (parent, child):
            if p.status in ("rejected", "closed"):
                raise Conflict(f"{p.legal_name} is {p.status}")
        if parent_id == data.child_partner_id:
            raise Unprocessable("A partner cannot be its own parent")
        if (await uow.execute("select 1 from public.b2b_partner_relationships where child_partner_id = :c",
                              {"c": data.child_partner_id})).first():
            raise Conflict(f"{child.legal_name} already has a parent partner")
        cycle = (await uow.execute(
            """with recursive ancestors(id) as (
                 select cast(:parent as uuid)
                 union select r.parent_partner_id from public.b2b_partner_relationships r
                       join ancestors a on r.child_partner_id = a.id)
               select 1 from ancestors where id = :child""",
            {"parent": parent_id, "child": data.child_partner_id})).first()
        if cycle:
            raise Conflict("That relationship would create a loop in the partner hierarchy")
        from app.modules.resellers.service import check_attach  # resellers imports this module
        await check_attach(uow, parent, child)
        rel_id = (await uow.execute(
            """insert into public.b2b_partner_relationships (parent_partner_id, child_partner_id, relationship_type,
                                                             created_by)
               values (:p, :c, :t, :by) returning id""",
            {"p": parent_id, "c": data.child_partner_id, "t": data.relationship_type,
             "by": uow.principal.user_id})).scalar_one()
        rel = next(r for r in await queries.relationships(uow, parent_id) if r.id == rel_id)
    await audit.record(uow, action="partner.relationship_added", resource_type="partner", resource_id=parent_id,
                       tenant_id=parent.tenant_id, after=rel.model_dump(mode="json"))
    return rel


async def remove_relationship(uow: UnitOfWork, parent_id: UUID, relationship_id: UUID) -> None:
    await require_permission(uow, "partners.manage")
    async with uow.system():
        parent = await queries.partner_row(uow, parent_id)
        rel = next((r for r in await queries.relationships(uow, parent_id)
                    if r.id == relationship_id and r.parent_partner_id == parent_id), None)
        if rel is None:
            raise NotFound("Relationship not found")
        await uow.execute("delete from public.b2b_partner_relationships where id = :id", {"id": relationship_id})
    await audit.record(uow, action="partner.relationship_removed", resource_type="partner", resource_id=parent_id,
                       tenant_id=parent.tenant_id, before=rel.model_dump(mode="json"))
