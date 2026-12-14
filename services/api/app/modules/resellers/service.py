"""Wholesaler / reseller network (blueprint P5).

A parent partner (agency or wholesaler with hierarchy enabled by staff) sells through partners below it.
It sets terms for each partner directly below it; the terms of every upstream partner are added to the
downstream partner's net when it prices a sale (see pricing.engine). Parents see their downstream sales
and statements, but not travellers, customers or the downstream partner's own margin.
"""

import json
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.core.money import ZERO
from app.modules.agency.access import Agent, holds_anywhere_in_partner, load_agent, require_agent
from app.modules.notifications.service import queue_email
from app.modules.partners import queries as partner_queries
from app.modules.partners.schemas import PartnerApplication
from app.modules.partners.service import _insert_partner
from app.modules.resellers.chain import CHAIN_SQL, MAX_DEPTH
from app.modules.resellers.schemas import (
    DownstreamBooking,
    DownstreamCreate,
    DownstreamPartner,
    DownstreamUpdate,
    NetworkOut,
    ResellerTermsIn,
    ResellerTermsOut,
    StatementLine,
    StatementOut,
    TermsOverride,
    UpstreamPartner,
)

SELLING_TYPES = ("agency", "wholesaler")
CHILD_TYPE = {"sub_agent": "agency", "sub_reseller": "wholesaler", "corporate_client": "corporate"}

DOWN_SQL = """
    with recursive down(partner_id, parent_id, relationship_id, relationship_type, account_reference, depth,
                        linked_at, allow_own_branding) as (
        select r.child_partner_id, r.parent_partner_id, r.id, r.relationship_type, r.account_reference, 1,
               r.created_at, r.allow_own_branding
        from public.b2b_partner_relationships r where r.parent_partner_id = :p
      union all
        select r.child_partner_id, r.parent_partner_id, r.id, r.relationship_type, r.account_reference,
               down.depth + 1, r.created_at, r.allow_own_branding
        from public.b2b_partner_relationships r join down on r.parent_partner_id = down.partner_id
        where down.depth < 10
    )
    select down.*, c.partner_code, coalesce(c.trading_name, c.legal_name) as name, c.partner_type::text as ptype,
           c.status::text as status, coalesce(pp.trading_name, pp.legal_name) as parent_name
    from down
    join public.b2b_partners c on c.id = down.partner_id
    join public.b2b_partners pp on pp.id = down.parent_id
    order by down.depth, name
"""

TERMS_SQL = """
    select t.id, t.relationship_id, t.markup_percent, t.markup_fixed, t.per_passenger, t.currency, t.note, t.overrides,
           t.effective_from, t.effective_to, coalesce(u.full_name, u.email::text) as created_by_name
    from public.b2b_reseller_terms t left join public.user_profiles u on u.id = t.created_by
"""


# ------------------------------------------------------------------ access --
async def _seller(uow: UnitOfWork, agent: Agent) -> Agent:
    if agent.partner_type not in SELLING_TYPES:
        raise Forbidden("Reseller networks are for agencies and wholesalers", extra={"code": "not_reseller"})
    return agent


async def require_manager(uow: UnitOfWork) -> Agent:
    return await _seller(uow, await require_agent(uow, "resellers.manage"))


async def require_reader(uow: UnitOfWork) -> Agent:
    agent = await _seller(uow, await load_agent(uow))
    for perm in ("resellers.manage", "reports.read"):
        if await holds_anywhere_in_partner(uow, agent, perm):
            return agent
    raise Forbidden("Missing permission 'resellers.manage' or 'reports.read'")


# ------------------------------------------------------------------ helpers --
def _terms(r: Any) -> ResellerTermsOut:
    return ResellerTermsOut(id=r.id, markup_percent=r.markup_percent, markup_fixed=r.markup_fixed,
                            per_passenger=r.per_passenger, currency=r.currency.strip(), note=r.note,
                            overrides=[TermsOverride(**o) for o in r.overrides or []],
                            effective_from=r.effective_from, effective_to=r.effective_to,
                            created_by_name=r.created_by_name)


async def _open_terms(uow: UnitOfWork, relationship_ids: list[UUID]) -> dict[UUID, ResellerTermsOut]:
    if not relationship_ids:
        return {}
    rows = await uow.execute(TERMS_SQL + " where t.relationship_id = any(:ids) and t.effective_to is null",
                             {"ids": relationship_ids})
    return {r.relationship_id: _terms(r) for r in rows}


async def upstream_levels(uow: UnitOfWork, partner_id: UUID) -> int:
    return len((await uow.execute(CHAIN_SQL, {"p": partner_id})).all())


async def downstream_height(uow: UnitOfWork, partner_id: UUID) -> int:
    return max((r.depth for r in await uow.execute(DOWN_SQL, {"p": partner_id})), default=0)


async def check_attach(uow: UnitOfWork, parent: Any, child: Any) -> None:
    """Rules for putting `child` below `parent` (staff and partner paths). Runs as the backend."""
    if parent.currency.strip() != child.currency.strip():
        raise Unprocessable(f"{child.legal_name} must sell in {parent.currency.strip()}, the currency of "
                            f"{parent.legal_name}", extra={"code": "currency_mismatch"})
    levels = await upstream_levels(uow, parent.id) + 1 + await downstream_height(uow, child.id)
    if levels > MAX_DEPTH - 1:
        raise Conflict(f"A network can have at most {MAX_DEPTH} levels", extra={"code": "too_deep"})


async def _set_terms(uow: UnitOfWork, relationship_id: UUID, parent_id: UUID, child_id: UUID, currency: str,
                     body: ResellerTermsIn, user_id: UUID) -> None:
    await uow.execute("update public.b2b_reseller_terms set effective_to = now() "
                      "where relationship_id = :r and effective_to is null", {"r": relationship_id})
    await uow.execute(
        """insert into public.b2b_reseller_terms (relationship_id, parent_partner_id, child_partner_id,
                                                   markup_percent, markup_fixed, per_passenger, currency, note,
                                                   overrides, created_by)
           values (:r, :p, :c, :pct, :fixed, :pp, :cur, :note, cast(:ov as jsonb), :by)""",
        {"r": relationship_id, "p": parent_id, "c": child_id, "pct": body.markup_percent,
         "fixed": body.markup_fixed, "pp": body.per_passenger, "cur": currency, "note": body.note,
         "ov": json.dumps([o.model_dump(mode="json", exclude_none=True) for o in body.overrides]), "by": user_id})


# ------------------------------------------------------------------ network --
async def network(uow: UnitOfWork) -> NetworkOut:
    agent = await _seller(uow, await load_agent(uow))
    can_manage = await holds_anywhere_in_partner(uow, agent, "resellers.manage")
    if not can_manage and not await holds_anywhere_in_partner(uow, agent, "reports.read"):
        raise Forbidden("Missing permission 'resellers.manage' or 'reports.read'")
    async with uow.system():
        me = await partner_queries.partner_row(uow, agent.partner_id)
        hierarchy = (await partner_queries.settings(uow, agent.partner_id)).hierarchy_enabled
        up_rows = (await uow.execute(CHAIN_SQL, {"p": agent.partner_id})).all()
        down_rows = (await uow.execute(DOWN_SQL, {"p": agent.partner_id})).all()
        rel_ids = [r.relationship_id for r in up_rows if r.depth == 1]
        rel_ids += [r.relationship_id for r in down_rows if r.depth == 1]
        terms = await _open_terms(uow, rel_ids)
    upstream = [UpstreamPartner(partner_code=r.partner_code, name=r.parent_name, depth=r.depth,
                                relationship_type=r.relationship_type if r.depth == 1 else None,
                                terms=terms.get(r.relationship_id) if r.depth == 1 else None)
                for r in sorted(up_rows, key=lambda r: r.depth)]
    downstream = [DownstreamPartner(
        partner_id=r.partner_id, partner_code=r.partner_code, name=r.name, partner_type=r.ptype, status=r.status,
        relationship_id=r.relationship_id, relationship_type=r.relationship_type, depth=r.depth,
        parent_partner_id=r.parent_id, parent_name=r.parent_name,
        account_reference=r.account_reference if r.depth == 1 else None,
        terms=terms.get(r.relationship_id) if r.depth == 1 else None, created_at=r.linked_at,
        allow_branding=r.allow_own_branding if r.depth == 1 else None) for r in down_rows]
    return NetworkOut(partner_id=agent.partner_id, name=agent.partner_name, currency=agent.currency,
                      can_manage=can_manage, hierarchy_enabled=hierarchy,
                      can_refer=can_manage and hierarchy and len(up_rows) < MAX_DEPTH - 1 and me.status == "active",
                      upstream=upstream, downstream=downstream)


async def _direct_child(uow: UnitOfWork, agent: Agent, child_id: UUID) -> Any:
    row = (await uow.execute(
        """select r.id, r.child_partner_id, r.account_reference, r.allow_own_branding
           from public.b2b_partner_relationships r
           where r.parent_partner_id = :p and r.child_partner_id = :c""",
        {"p": agent.partner_id, "c": child_id})).first()
    if row is None:
        raise NotFound("That partner is not directly below you")
    return row


async def refer(uow: UnitOfWork, body: DownstreamCreate) -> NetworkOut:
    agent = await require_manager(uow)
    async with uow.system():
        parent = await partner_queries.partner_row(uow, agent.partner_id)
        if not (await partner_queries.settings(uow, agent.partner_id)).hierarchy_enabled:
            raise Forbidden("Your account is not set up to have partners below it; ask your account manager",
                            extra={"code": "hierarchy_disabled"})
        if body.relationship_type == "sub_reseller" and parent.partner_type != "wholesaler":
            raise Unprocessable("Only wholesalers can have sub-resellers")
        if await upstream_levels(uow, parent.id) + 1 > MAX_DEPTH - 1:
            raise Conflict(f"A network can have at most {MAX_DEPTH} levels", extra={"code": "too_deep"})
        email = str(body.contact_email).lower()
        if (await uow.execute(
                """select 1 from public.b2b_partners p join public.b2b_partner_profiles pr on pr.partner_id = p.id
                   where pr.contact_email = :e and p.status not in ('rejected', 'closed')""", {"e": email})).first():
            raise Conflict("A partner with this contact email already exists", extra={"code": "duplicate_contact"})
        application = PartnerApplication(
            partner_type=CHILD_TYPE[body.relationship_type], legal_name=body.legal_name,  # type: ignore[arg-type]
            trading_name=body.trading_name, country=body.country, currency=parent.currency.strip(),
            contact_name=body.contact_name, contact_email=body.contact_email, contact_phone=body.contact_phone,
            registration_number=body.registration_number, iata_number=body.iata_number, address=body.address,
            message=body.message)
        notes = f"Referred by {parent.legal_name} ({parent.partner_code})" + (
            f": {body.message}" if body.message else "")
        child_id = await _insert_partner(uow, application, created_via="reseller", created_by=agent.user_id,
                                         notes=notes)
        rel_id = (await uow.execute(
            """insert into public.b2b_partner_relationships (parent_partner_id, child_partner_id, relationship_type,
                                                             account_reference, created_by, allow_own_branding)
               values (:p, :c, :t, :ref, :by, :brand) returning id""",
            {"p": parent.id, "c": child_id, "t": body.relationship_type,
             "ref": (body.account_reference or "").strip() or None, "by": agent.user_id,
             "brand": body.allow_branding})).scalar_one()
        await _set_terms(uow, rel_id, parent.id, child_id, parent.currency.strip(), body.terms, agent.user_id)
        child = await partner_queries.partner_row(uow, child_id)
    await queue_email(uow, tenant_id=child.tenant_id, template="partner_application_received", recipient=email,
                      payload={"name": body.contact_name, "legal_name": body.legal_name},
                      dedupe_key=f"partner-application:{child_id}")
    await audit.record(uow, action="partner.referred", resource_type="partner", resource_id=child_id,
                       tenant_id=child.tenant_id,
                       after={"partner_code": child.partner_code, "parent_partner_id": str(parent.id),
                              "relationship_type": body.relationship_type, "allow_branding": body.allow_branding,
                              "terms": body.terms.model_dump(mode="json")})
    return await network(uow)


async def set_terms(uow: UnitOfWork, child_id: UUID, body: ResellerTermsIn) -> NetworkOut:
    agent = await require_manager(uow)
    async with uow.system():
        rel = await _direct_child(uow, agent, child_id)
        before = await _open_terms(uow, [rel.id])
        await _set_terms(uow, rel.id, agent.partner_id, child_id, agent.currency, body, agent.user_id)
    await audit.record(uow, action="reseller.terms_changed", resource_type="partner", resource_id=child_id,
                       tenant_id=agent.tenant_id,
                       before=before[rel.id].model_dump(mode="json") if rel.id in before else None,
                       after=body.model_dump(mode="json"))
    return await network(uow)


async def update_downstream(uow: UnitOfWork, child_id: UUID, body: DownstreamUpdate) -> NetworkOut:
    agent = await require_manager(uow)
    given = body.model_fields_set or {"account_reference"}
    async with uow.system():
        rel = await _direct_child(uow, agent, child_id)
        if "account_reference" in given:
            await uow.execute("update public.b2b_partner_relationships set account_reference = :ref where id = :id",
                              {"ref": (body.account_reference or "").strip() or None, "id": rel.id})
        if "allow_branding" in given and body.allow_branding is not None:
            await uow.execute("update public.b2b_partner_relationships set allow_own_branding = :b where id = :id",
                              {"b": body.allow_branding, "id": rel.id})
    if "account_reference" in given:
        await audit.record(uow, action="reseller.account_reference_changed", resource_type="partner",
                           resource_id=child_id, tenant_id=agent.tenant_id,
                           before={"account_reference": rel.account_reference},
                           after={"account_reference": body.account_reference})
    if "allow_branding" in given and body.allow_branding is not None \
            and body.allow_branding != rel.allow_own_branding:
        await audit.record(uow, action="reseller.branding_allowed" if body.allow_branding
                           else "reseller.branding_withdrawn", resource_type="partner", resource_id=child_id,
                           tenant_id=agent.tenant_id, before={"allow_branding": rel.allow_own_branding},
                           after={"allow_branding": body.allow_branding})
    return await network(uow)


async def terms_history(uow: UnitOfWork, child_id: UUID) -> list[ResellerTermsOut]:
    agent = await require_reader(uow)
    async with uow.system():
        rel = await _direct_child(uow, agent, child_id)
        rows = await uow.execute(TERMS_SQL + " where t.relationship_id = :r order by t.effective_from desc",
                                 {"r": rel.id})
        return [_terms(r) for r in rows]


# ---------------------------------------------------------------- reporting --
async def bookings(uow: UnitOfWork, *, partner_id: UUID | None, status: str | None, date_from: date | None,
                   date_to: date | None, reference: str | None, limit: int, offset: int) -> list[DownstreamBooking]:
    agent = await require_reader(uow)
    async with uow.system():
        rows = await uow.execute(
            """
            select b.id, b.reference, b.status::text as status, b.created_at, b.ticketed_at, b.partner_id,
                   p.partner_code, coalesce(p.trading_name, p.legal_name) as partner_name,
                   cardinality(b.reseller_path) - array_position(b.reseller_path, :me) + 1 as depth,
                   b.downstream_reference, b.currency,
                   (select string_agg(i.origin || '→' || i.destination, ' / ' order by i.sequence)
                      from public.booking_items i where i.booking_id = b.id) as route,
                   (select min(i.departure_at) from public.booking_items i where i.booking_id = b.id) as departure_at,
                   (select count(*) from public.booking_passengers x where x.booking_id = b.id) as passengers,
                   s.total_amount - s.agency_markup_amount as net_amount,
                   coalesce((select sum((m->>'amount')::numeric) from jsonb_array_elements(s.reseller_markups) m
                              where m->>'partner_id' = cast(:me as text)), 0) as my_markup_amount,
                   (select e.status from public.b2b_earnings e where e.booking_id = b.id
                      and e.kind = 'reseller_markup' and e.partner_id = :me) as my_markup_status
            from public.bookings b
            join public.b2b_partners p on p.id = b.partner_id
            join public.booking_commercial_snapshots s on s.booking_id = b.id
            where :me = any(b.reseller_path)
              and (cast(:pid as uuid) is null or b.partner_id = :pid
                   or b.reseller_path @> array[cast(:pid as uuid)])
              and (cast(:status as text) is null or b.status::text = :status)
              and (cast(:f as date) is null or b.created_at >= cast(:f as date))
              and (cast(:t as date) is null or b.created_at < cast(:t as date) + 1)
              and (cast(:ref as text) is null or b.reference ilike :ref or b.downstream_reference ilike :ref)
            order by b.created_at desc limit :limit offset :offset
            """,
            {"me": agent.partner_id, "pid": partner_id, "status": status, "f": date_from, "t": date_to,
             "ref": f"%{reference.strip()}%" if reference else None, "limit": limit, "offset": offset})
        return [DownstreamBooking(**r._mapping) for r in rows]


async def statement(uow: UnitOfWork, date_from: date, date_to: date) -> StatementOut:
    """Markup earned from downstream sales ticketed in the period, by selling partner."""
    agent = await require_reader(uow)
    async with uow.system():
        rows = (await uow.execute(
            """
            select b.partner_id, p.partner_code, coalesce(p.trading_name, p.legal_name) as partner_name,
                   min(cardinality(b.reseller_path) - array_position(b.reseller_path, :me) + 1) as depth,
                   count(*) as bookings,
                   sum((select count(*) from public.booking_passengers x where x.booking_id = b.id)) as passengers,
                   sum(s.total_amount - s.agency_markup_amount) as net_sales,
                   sum(e.amount) as my_markup,
                   sum(e.amount) filter (where e.status = 'earned') as earned_unpaid,
                   sum(e.amount) filter (where e.status = 'paid') as paid
            from public.b2b_earnings e
            join public.bookings b on b.id = e.booking_id
            join public.b2b_partners p on p.id = b.partner_id
            join public.booking_commercial_snapshots s on s.booking_id = b.id
            where e.partner_id = :me and e.kind = 'reseller_markup'
              and e.earned_at >= cast(:f as date) and e.earned_at < cast(:t as date) + 1
            group by b.partner_id, p.partner_code, p.trading_name, p.legal_name
            order by my_markup desc
            """, {"me": agent.partner_id, "f": date_from, "t": date_to})).all()
    lines = [StatementLine(partner_id=r.partner_id, partner_code=r.partner_code, partner_name=r.partner_name,
                           depth=r.depth, bookings=r.bookings, passengers=r.passengers or 0,
                           net_sales=r.net_sales, my_markup=r.my_markup, currency=agent.currency) for r in rows]
    total = sum((r.my_markup for r in rows), ZERO)
    return StatementOut(
        date_from=date_from, date_to=date_to, currency=agent.currency, bookings=sum(r.bookings for r in rows),
        net_sales=sum((r.net_sales for r in rows), ZERO), my_markup=total,
        earned_unpaid=sum((r.earned_unpaid or ZERO for r in rows), ZERO),
        paid=sum((r.paid or ZERO for r in rows), Decimal(0)), lines=lines)


async def staff_set_terms(uow: UnitOfWork, parent_id: UUID, relationship_id: UUID,
                          body: ResellerTermsIn) -> list[ResellerTermsOut]:
    """Platform staff set terms on a relationship on the parent partner's behalf (partners.manage, audited)."""
    from app.core.permissions import require_permission

    await require_permission(uow, "partners.manage")
    assert uow.principal is not None
    async with uow.system():
        rel = (await uow.execute(
            """select r.id, r.child_partner_id, p.currency, p.tenant_id from public.b2b_partner_relationships r
               join public.b2b_partners p on p.id = r.parent_partner_id
               where r.id = :id and r.parent_partner_id = :p""", {"id": relationship_id, "p": parent_id})).first()
        if rel is None:
            raise NotFound("Relationship not found")
        before = await _open_terms(uow, [rel.id])
        await _set_terms(uow, rel.id, parent_id, rel.child_partner_id, rel.currency.strip(), body,
                         uow.principal.user_id)
        rows = await uow.execute(TERMS_SQL + " where t.relationship_id = :r order by t.effective_from desc",
                                 {"r": rel.id})
        history = [_terms(r) for r in rows]
    await audit.record(uow, action="reseller.terms_changed", resource_type="partner", resource_id=rel.child_partner_id,
                       tenant_id=rel.tenant_id,
                       before=before[rel.id].model_dump(mode="json") if rel.id in before else None,
                       after=body.model_dump(mode="json"),
                       metadata={"by_staff": True, "parent_partner_id": str(parent_id)})
    return history


async def staff_terms_history(uow: UnitOfWork, parent_id: UUID, relationship_id: UUID) -> list[ResellerTermsOut]:
    from app.core.permissions import require_permission

    await require_permission(uow, "partners.read")
    async with uow.system():
        rows = await uow.execute(
            TERMS_SQL + " where t.relationship_id = :r and t.parent_partner_id = :p order by t.effective_from desc",
            {"r": relationship_id, "p": parent_id})
        return [_terms(r) for r in rows]
