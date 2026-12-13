"""Pricing profiles (platform terms for groups of partners) and partners' own markup rules (blueprint §9.4).

Rules are never edited in place: bookings keep the ids of the rules that priced
them. A change ends the current rule (effective_to = now) and adds a new one.
"""

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.modules.pricing.schemas import (
    ProfileIn,
    ProfileOut,
    ProfilePartner,
    ProfileRuleIn,
    ProfileSummary,
    ProfileUpdate,
    RuleIn,
    RuleOut,
)

RULE_COLUMNS = """r.id, r.name, r.kind::text as kind, r.product, r.percent, r.fixed_amount, r.currency, r.per_passenger,
                  r.conditions, r.priority, r.effective_from, r.effective_to, r.is_active,
                  (r.is_active and r.effective_from <= now() and (r.effective_to is null or r.effective_to > now()))
                    as in_force,
                  r.created_at, coalesce(u.full_name, u.email::text) as created_by_name"""


def _rule(row: Any) -> RuleOut:
    return RuleOut(**{**row._mapping, "conditions": {k: str(v) for k, v in row.conditions.items()}})


async def list_profiles(uow: UnitOfWork) -> list[ProfileSummary]:
    async with uow.system():
        rows = (await uow.execute(
            """select p.id, p.name, p.description, p.status, p.created_at,
                      (select count(*) from public.pricing_rules r
                        where r.pricing_profile_id = p.id and r.is_active
                          and (r.effective_to is null or r.effective_to > now())) as rule_count,
                      (select count(*) from public.b2b_partner_settings s where s.pricing_profile_id = p.id)
                        as partner_count
               from public.b2b_pricing_profiles p order by p.status, p.name""")).all()
    return [ProfileSummary(**r._mapping) for r in rows]


async def get_profile(uow: UnitOfWork, profile_id: UUID) -> ProfileOut:
    summary = next((p for p in await list_profiles(uow) if p.id == profile_id), None)
    if summary is None:
        raise NotFound("Pricing profile not found")
    async with uow.system():
        rules = (await uow.execute(
            f"""select {RULE_COLUMNS} from public.pricing_rules r
                left join public.user_profiles u on u.id = r.created_by
                where r.pricing_profile_id = :id
                order by (r.effective_to is null or r.effective_to > now()) desc, r.kind, r.priority,
                         r.effective_from desc""", {"id": profile_id})).all()
        partners = (await uow.execute(
            """select p.id, p.partner_code, p.legal_name from public.b2b_partner_settings s
               join public.b2b_partners p on p.id = s.partner_id where s.pricing_profile_id = :id
               order by p.legal_name""", {"id": profile_id})).all()
    return ProfileOut(**summary.model_dump(), rules=[_rule(r) for r in rules],
                      partners=[ProfilePartner(**r._mapping) for r in partners])


async def create_profile(uow: UnitOfWork, tenant_id: UUID, body: ProfileIn) -> ProfileOut:
    async with uow.system():
        exists = (await uow.execute("select 1 from public.b2b_pricing_profiles where tenant_id = :t and name = :n",
                                    {"t": tenant_id, "n": body.name})).first()
        if exists:
            raise Conflict("A profile with that name already exists", extra={"code": "duplicate_name"})
        pid = (await uow.execute(
            "insert into public.b2b_pricing_profiles (tenant_id, name, description, created_by) "
            "values (:t, :n, :d, :by) returning id",
            {"t": tenant_id, "n": body.name, "d": body.description,
             "by": uow.principal.user_id if uow.principal else None})).scalar_one()
    await audit.record(uow, action="pricing_profile.created", resource_type="pricing_profile", resource_id=pid,
                       tenant_id=tenant_id, after=body.model_dump())
    return await get_profile(uow, pid)


async def update_profile(uow: UnitOfWork, profile_id: UUID, body: ProfileUpdate) -> ProfileOut:
    before = await get_profile(uow, profile_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("status") == "archived" and before.partners:
        raise Conflict("Move its partners to another profile before archiving", extra={"code": "profile_in_use"})
    if changes:
        sets = ", ".join(f"{k} = :{k}" for k in changes)
        async with uow.system():
            await uow.execute(f"update public.b2b_pricing_profiles set {sets} where id = :id",
                              {"id": profile_id, **changes})
        await audit.record(uow, action="pricing_profile.updated", resource_type="pricing_profile",
                           resource_id=profile_id, before={k: getattr(before, k) for k in changes}, after=changes)
    return await get_profile(uow, profile_id)


async def _insert_rule(uow: UnitOfWork, *, kind: str, body: RuleIn, currency: str, profile_id: UUID | None = None,
                       partner_id: UUID | None = None, channel: str = "b2b", tenant_id: UUID | None = None) -> UUID:
    conditions = body.conditions.model_dump(exclude_none=True)
    async with uow.system():
        rid = (await uow.execute(
            """insert into public.pricing_rules
                 (name, kind, sales_channel, tenant_id, pricing_profile_id, partner_id, conditions, percent,
                  fixed_amount, currency, per_passenger, priority, effective_from, effective_to, created_by, product)
               values (:name, cast(:kind as public.pricing_rule_kind), cast(:channel as public.sales_channel),
                       :tenant, :profile, :partner,
                       cast(:cond as jsonb), :pct, :fixed, :cur, :pp, :prio, coalesce(:ef, now()), :et, :by,
                       :product)
               returning id""",
            {"name": body.name, "product": body.product, "kind": kind, "channel": channel, "tenant": tenant_id,
             "profile": profile_id, "partner": partner_id,
             "cond": json.dumps(conditions), "pct": body.percent, "fixed": body.fixed_amount, "cur": currency,
             "pp": body.per_passenger, "prio": body.priority, "ef": body.effective_from, "et": body.effective_to,
             "by": uow.principal.user_id if uow.principal else None})).scalar_one()
    await audit.record(uow, action="pricing_rule.created", resource_type="pricing_rule", resource_id=rid,
                       tenant_id=tenant_id,
                       after={"kind": kind, "profile_id": str(profile_id) if profile_id else None,
                              "partner_id": str(partner_id) if partner_id else None,
                              **body.model_dump(mode="json")})
    return rid


async def add_profile_rule(uow: UnitOfWork, profile_id: UUID, body: ProfileRuleIn, currency: str) -> ProfileOut:
    profile = await get_profile(uow, profile_id)
    if profile.status != "active":
        raise Conflict("The profile is archived")
    await _insert_rule(uow, kind=body.kind, body=body, currency=currency, profile_id=profile_id)
    return await get_profile(uow, profile_id)


async def end_rule(uow: UnitOfWork, rule_id: UUID, *, profile_id: UUID | None = None,
                   partner_id: UUID | None = None, tenant_id: UUID | None = None) -> None:
    """Stop a rule from now on. Bookings already priced with it keep their snapshot."""
    async with uow.system():
        row = (await uow.execute(
            """update public.pricing_rules
                  set effective_to = greatest(effective_from + interval '1 second', now()), is_active = false
                where id = :id and pricing_profile_id is not distinct from :profile
                  and partner_id is not distinct from :partner and tenant_id is not distinct from :tenant
                  and (effective_to is null or effective_to > now()) and is_active
                returning id""", {"id": rule_id, "profile": profile_id, "partner": partner_id,
                                  "tenant": tenant_id})).first()
    if row is None:
        raise NotFound("No rule in force with that id")
    await audit.record(uow, action="pricing_rule.ended", resource_type="pricing_rule", resource_id=rule_id,
                       metadata={"ended_at": datetime.now(UTC).isoformat()})


async def assign_profile(uow: UnitOfWork, partner_id: UUID, profile_id: UUID | None) -> None:
    async with uow.system():
        if profile_id is not None:
            status = (await uow.execute("select status from public.b2b_pricing_profiles where id = :id",
                                        {"id": profile_id})).scalar()
            if status is None:
                raise NotFound("Pricing profile not found")
            if status != "active":
                raise Unprocessable("The profile is archived")
        before = (await uow.execute(
            "update public.b2b_partner_settings s set pricing_profile_id = :pp "
            "from public.b2b_partner_settings old where s.partner_id = :p and old.partner_id = s.partner_id "
            "returning old.pricing_profile_id", {"p": partner_id, "pp": profile_id})).first()
    if before is None:
        raise NotFound("Partner not found")
    await audit.record(uow, action="partner.pricing_profile_assigned", resource_type="partner",
                       resource_id=partner_id,
                       before={"pricing_profile_id": str(before.pricing_profile_id) if before.pricing_profile_id
                               else None},
                       after={"pricing_profile_id": str(profile_id) if profile_id else None})


async def partner_rules(uow: UnitOfWork, partner_id: UUID) -> list[RuleOut]:
    async with uow.system():
        rows = (await uow.execute(
            f"""select {RULE_COLUMNS} from public.pricing_rules r
                left join public.user_profiles u on u.id = r.created_by
                where r.partner_id = :p
                order by (r.effective_to is null or r.effective_to > now()) desc, r.priority, r.effective_from desc""",
            {"p": partner_id})).all()
    return [_rule(r) for r in rows]


async def add_partner_markup(uow: UnitOfWork, partner_id: UUID, currency: str, body: RuleIn) -> list[RuleOut]:
    await _insert_rule(uow, kind="agency_markup", body=body, currency=currency, partner_id=partner_id)
    return await partner_rules(uow, partner_id)
