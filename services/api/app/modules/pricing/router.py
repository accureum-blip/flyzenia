"""Pricing administration: profiles for partners (staff) and the partner's own markup (partner users)."""

from uuid import UUID

from fastapi import APIRouter

from app.core.auth import CurrentPrincipal
from app.core.db import Uow
from app.core.errors import Unprocessable
from app.core.permissions import require_permission
from app.modules.agency.access import require_agent
from app.modules.funds.accounts import partner_ref
from app.modules.pricing import profiles
from app.modules.pricing.schemas import (
    ProfileAssignment,
    ProfileIn,
    ProfileOut,
    ProfileRuleIn,
    ProfileSummary,
    ProfileUpdate,
    RuleIn,
    RuleOut,
)

admin_router = APIRouter(prefix="/v1/admin", tags=["pricing"])
partner_router = APIRouter(prefix="/v1/partner", tags=["pricing"])


@admin_router.get("/pricing-profiles", response_model=list[ProfileSummary], summary="Pricing profiles")
async def list_profiles(principal: CurrentPrincipal, uow: Uow) -> list[ProfileSummary]:
    await require_permission(uow, "pricing.read")
    return await profiles.list_profiles(uow)


@admin_router.post("/pricing-profiles", status_code=201, response_model=ProfileOut, summary="Create a profile")
async def create_profile(body: ProfileIn, principal: CurrentPrincipal, uow: Uow) -> ProfileOut:
    await require_permission(uow, "pricing.manage")
    if principal.tenant_id is None:
        raise Unprocessable("Your account is not attached to a tenant", extra={"code": "no_tenant"})
    return await profiles.create_profile(uow, principal.tenant_id, body)


@admin_router.get("/pricing-profiles/{profile_id}", response_model=ProfileOut,
                  summary="Profile with its rules (current and past) and partners")
async def get_profile(profile_id: UUID, principal: CurrentPrincipal, uow: Uow) -> ProfileOut:
    await require_permission(uow, "pricing.read")
    return await profiles.get_profile(uow, profile_id)


@admin_router.patch("/pricing-profiles/{profile_id}", response_model=ProfileOut, summary="Rename or archive")
async def update_profile(profile_id: UUID, body: ProfileUpdate, principal: CurrentPrincipal, uow: Uow) -> ProfileOut:
    await require_permission(uow, "pricing.manage")
    return await profiles.update_profile(uow, profile_id, body)


@admin_router.post("/pricing-profiles/{profile_id}/rules", status_code=201, response_model=ProfileOut,
                   summary="Add a markup, fee, negotiated discount or commission rule")
async def add_rule(profile_id: UUID, body: ProfileRuleIn, principal: CurrentPrincipal, uow: Uow,
                   currency: str = "GBP") -> ProfileOut:
    await require_permission(uow, "pricing.manage")
    return await profiles.add_profile_rule(uow, profile_id, body, currency.upper()[:3])


@admin_router.post("/pricing-profiles/{profile_id}/rules/{rule_id}/end", response_model=ProfileOut,
                   summary="Stop a rule from now on (bookings keep their snapshot)")
async def end_rule(profile_id: UUID, rule_id: UUID, principal: CurrentPrincipal, uow: Uow) -> ProfileOut:
    await require_permission(uow, "pricing.manage")
    await profiles.end_rule(uow, rule_id, profile_id=profile_id)
    return await profiles.get_profile(uow, profile_id)


@admin_router.put("/partners/{partner_id}/pricing-profile", response_model=ProfileAssignment,
                  summary="Put a partner on a pricing profile")
async def assign_profile(partner_id: UUID, body: ProfileAssignment, principal: CurrentPrincipal,
                         uow: Uow) -> ProfileAssignment:
    await require_permission(uow, "pricing.manage")
    await profiles.assign_profile(uow, partner_id, body.pricing_profile_id)
    return body


@admin_router.get("/partners/{partner_id}/markups", response_model=list[RuleOut],
                  summary="A partner's own markup rules")
async def partner_markups(partner_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[RuleOut]:
    await require_permission(uow, "pricing.read")
    return await profiles.partner_rules(uow, partner_id)


# ------------------------------------------------------------------ partner side --
@partner_router.get("/markups", response_model=list[RuleOut], summary="Your agency markup rules")
async def my_markups(principal: CurrentPrincipal, uow: Uow) -> list[RuleOut]:
    agent = await require_agent(uow, "pricing.read")
    return await profiles.partner_rules(uow, agent.partner_id)


@partner_router.post("/markups", status_code=201, response_model=list[RuleOut],
                     summary="Add a markup on what your customers pay (in your currency)")
async def add_markup(body: RuleIn, principal: CurrentPrincipal, uow: Uow) -> list[RuleOut]:
    agent = await require_agent(uow, "pricing.manage")
    await require_permission(uow, "pricing.manage", "partner", agent.partner_id)
    ref = await partner_ref(uow, agent.partner_id)
    return await profiles.add_partner_markup(uow, agent.partner_id, ref.currency, body)


@partner_router.post("/markups/{rule_id}/end", response_model=list[RuleOut], summary="Stop a markup rule")
async def end_markup(rule_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[RuleOut]:
    agent = await require_agent(uow, "pricing.manage")
    await require_permission(uow, "pricing.manage", "partner", agent.partner_id)
    await profiles.end_rule(uow, rule_id, partner_id=agent.partner_id)
    return await profiles.partner_rules(uow, agent.partner_id)
