"""The agent desk: who is selling, for which partner, from which branch/team (blueprint §4.2, §9.2).

Every agency endpoint starts with require_agent(), which checks:
* the caller is an active member of an active partner,
* the partner's MFA requirement (an aal2 session) when it is switched on,
* the permission, in some scope inside that partner (the action then checks the exact scope).
"""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.errors import Forbidden, Unauthenticated


@dataclass(frozen=True, slots=True)
class Agent:
    user_id: UUID
    email: str | None
    partner_id: UUID
    partner_type: str
    partner_code: str
    partner_name: str
    tenant_id: UUID
    currency: str
    organisation_id: UUID | None
    parent_partner_id: UUID | None
    branch_id: UUID | None      # home branch (attribution)
    team_id: UUID | None        # home team (attribution)
    payment_methods: tuple[str, ...]
    max_booking_amount: Decimal | None
    daily_booking_limit: int | None
    pricing_profile_id: UUID | None = None

    @property
    def booking_scope(self) -> tuple[str, UUID]:
        """Most specific scope a booking made by this agent belongs to."""
        if self.team_id:
            return "team", self.team_id
        if self.branch_id:
            return "branch", self.branch_id
        return "partner", self.partner_id


async def load_agent(uow: UnitOfWork) -> Agent:
    p = uow.principal
    if p is None:
        raise Unauthenticated()
    async with uow.system():
        row = (await uow.execute(
            """
            select m.user_id, u.email::text as email, p.id as partner_id, p.partner_type::text as partner_type,
                   p.partner_code, coalesce(p.trading_name, p.legal_name) as partner_name, p.tenant_id, p.currency,
                   p.status::text as partner_status, m.status::text as membership_status,
                   o.id as organisation_id,
                   (select r.parent_partner_id from public.b2b_partner_relationships r
                     where r.child_partner_id = p.id and r.status = 'active') as parent_partner_id,
                   (select coalesce(a.branch_id, t.branch_id) from public.b2b_user_assignments a
                      left join public.b2b_teams t on t.id = a.team_id
                     where a.user_id = m.user_id order by a.team_id nulls last, a.created_at limit 1) as branch_id,
                   (select a.team_id from public.b2b_user_assignments a
                     where a.user_id = m.user_id and a.team_id is not null order by a.created_at limit 1) as team_id,
                   s.payment_methods, s.max_booking_amount, s.daily_booking_limit, s.require_mfa,
                   s.pricing_profile_id
            from public.b2b_partner_users m
            join public.b2b_partners p on p.id = m.partner_id
            join public.user_profiles u on u.id = m.user_id
            join public.b2b_partner_settings s on s.partner_id = p.id
            left join public.b2b_organisations o on o.partner_id = p.id
            where m.user_id = :uid
            """, {"uid": p.user_id})).first()
    if row is None or row.membership_status != "active":
        raise Forbidden("You are not an active member of a partner account", extra={"code": "not_partner_member"})
    if row.partner_status != "active":
        raise Forbidden(f"Your partner account is {row.partner_status.replace('_', ' ')}",
                        extra={"code": "partner_inactive"})
    if row.require_mfa and p.aal != "aal2":
        raise Forbidden("Your company requires two-factor authentication for this action",
                        extra={"code": "mfa_required"})
    return Agent(
        user_id=row.user_id, email=row.email, partner_id=row.partner_id, partner_type=row.partner_type,
        partner_code=row.partner_code, partner_name=row.partner_name, tenant_id=row.tenant_id,
        currency=row.currency.strip(), organisation_id=row.organisation_id, parent_partner_id=row.parent_partner_id,
        branch_id=row.branch_id, team_id=row.team_id, payment_methods=tuple(row.payment_methods),
        max_booking_amount=row.max_booking_amount, daily_booking_limit=row.daily_booking_limit,
        pricing_profile_id=row.pricing_profile_id,
    )


async def holds_anywhere_in_partner(uow: UnitOfWork, agent: Agent, permission: str) -> bool:
    """The permission in force at the partner, or any of its branches or teams."""
    return bool((await uow.execute(
        """select exists (select 1 from app.my_permissions() m
                          where m.permission_code = :perm
                            and m.scope_type in ('partner', 'branch', 'team')
                            and app.scope_partner(m.scope_type, m.scope_id) = :pid)""",
        {"perm": permission, "pid": agent.partner_id})).scalar())


async def require_agent(uow: UnitOfWork, permission: str) -> Agent:
    agent = await load_agent(uow)
    if not await holds_anywhere_in_partner(uow, agent, permission):
        raise Forbidden(f"Missing permission '{permission}'")
    return agent


async def require_in_scope(uow: UnitOfWork, permission: str, *, partner_id: UUID, branch_id: UUID | None,
                           team_id: UUID | None) -> None:
    """Permission at the record's own scope; partner and branch roles cover what sits below them."""
    scope = ("team", team_id) if team_id else ("branch", branch_id) if branch_id else ("partner", partner_id)
    if not await uow.has_permission(permission, scope[0], scope[1]):
        raise Forbidden(f"Missing permission '{permission}'")
