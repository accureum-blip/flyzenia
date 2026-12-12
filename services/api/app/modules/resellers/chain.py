"""The upstream chain of a partner: who sits above it and what each adds (blueprint P5)."""

from uuid import UUID

from app.core.db import UnitOfWork
from app.core.errors import Forbidden
from app.modules.pricing.engine import ResellerTerm

MAX_DEPTH = 3   # a root partner plus two levels below it

CHAIN_SQL = """
    with recursive up(child_id, parent_id, relationship_id, relationship_type, depth) as (
        select r.child_partner_id, r.parent_partner_id, r.id, r.relationship_type, 1
        from public.b2b_partner_relationships r
        where r.child_partner_id = :p and r.status = 'active'
      union all
        select r.child_partner_id, r.parent_partner_id, r.id, r.relationship_type, up.depth + 1
        from public.b2b_partner_relationships r join up on r.child_partner_id = up.parent_id
        where r.status = 'active' and up.depth < 10
    )
    select up.parent_id, up.relationship_id, up.relationship_type, up.depth, p.partner_code,
           p.status::text as parent_status,
           coalesce(p.trading_name, p.legal_name) as parent_name,
           t.id as terms_id, t.markup_percent, t.markup_fixed, t.currency, t.per_passenger, t.overrides
    from up
    join public.b2b_partners p on p.id = up.parent_id
    left join public.b2b_reseller_terms t on t.relationship_id = up.relationship_id and t.effective_to is null
    order by up.depth desc
"""


async def ancestors(uow: UnitOfWork, partner_id: UUID) -> list[UUID]:
    """Upstream partners, root first."""
    async with uow.system():
        return [r.parent_id for r in await uow.execute(CHAIN_SQL, {"p": partner_id})]


async def load_chain(uow: UnitOfWork, partner_id: UUID) -> tuple[tuple[ResellerTerm, ...], tuple[UUID, ...]]:
    """Terms that apply to sales by this partner and every upstream partner, root first.
    Every upstream partner must be active."""
    async with uow.system():
        rows = (await uow.execute(CHAIN_SQL, {"p": partner_id})).all()
    for r in rows:
        if r.parent_status != "active":
            raise Forbidden(f"Your upstream partner {r.parent_name} is {r.parent_status.replace('_', ' ')}; "
                            "you cannot sell through it at the moment", extra={"code": "upstream_inactive"})
    terms = tuple(
        ResellerTerm(partner_id=r.parent_id, relationship_id=r.relationship_id, terms_id=r.terms_id,
                     percent=r.markup_percent, fixed_amount=r.markup_fixed, currency=r.currency.strip(),
                     per_passenger=r.per_passenger, overrides=tuple(r.overrides or ()))
        for r in rows if r.terms_id is not None)
    return terms, tuple(r.parent_id for r in rows)
