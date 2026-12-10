"""Partner booking and quote lists. Rows are selected in the caller's own context, so RLS applies the
organisation visibility rules (agent: own; team/branch manager: theirs; owner/admin: all). Display
names are then filled in by the backend for the rows the caller is allowed to see."""

from datetime import datetime
from typing import Any
from uuid import UUID

from app.core.db import UnitOfWork
from app.modules.agency.access import Agent
from app.modules.agency.schemas import PartnerBookingSummary, QuoteSummary

QUOTE_STATUS_SQL = """case when q.status in ('open', 'sent') and q.valid_until <= now() then 'expired'
                          else q.status::text end"""


async def _names(uow: UnitOfWork, table: str, ids: list[UUID]) -> dict[UUID, Any]:
    if not ids:
        return {}
    async with uow.system():
        rows = await uow.execute(
            f"""select x.id, c.full_name as customer_name, br.name as branch_name, t.name as team_name,
                       coalesce(u.full_name, u.email::text) as agent_name
                from public.{table} x join public.customers c on c.id = x.customer_id
                left join public.b2b_branches br on br.id = x.branch_id
                left join public.b2b_teams t on t.id = x.team_id
                left join public.user_profiles u on u.id = x.{'booked_by_user_id' if table == 'bookings'
                                                                else 'created_by_user_id'}
                where x.id = any(:ids)""", {"ids": ids})
        return {r.id: r for r in rows}


async def partner_bookings(uow: UnitOfWork, agent: Agent, *, customer_id: UUID | None = None,
                           status: str | None = None, reference: str | None = None, mine: bool = False,
                           before: datetime | None = None, limit: int = 50) -> list[PartnerBookingSummary]:
    rows = (await uow.execute(
        """
        select b.id, b.reference, b.status::text as status, b.sales_channel::text as sales_channel, b.currency,
               b.total_amount, i.origin, i.destination, i.departure_at, b.contact_email::text as contact_email,
               b.created_at,
               (select p.given_name || ' ' || p.family_name from public.booking_passengers p
                 where p.booking_id = b.id order by p.sequence limit 1) as lead_passenger
        from public.bookings b
        left join public.booking_items i on i.booking_id = b.id and i.sequence = 1
        where b.partner_id = :pid
          and (cast(:cid as uuid) is null or b.customer_id = :cid)
          and (cast(:status as text) is null or b.status::text = :status)
          and (cast(:ref as text) is null or b.reference = upper(:ref))
          and (not :mine or b.booked_by_user_id = :uid)
          and (cast(:before as timestamptz) is null or b.created_at < :before)
        order by b.created_at desc limit :limit
        """,
        {"pid": agent.partner_id, "cid": customer_id, "status": status, "ref": reference, "mine": mine,
         "uid": agent.user_id, "before": before, "limit": limit})).all()
    names = await _names(uow, "bookings", [r.id for r in rows])
    return [PartnerBookingSummary(**r._mapping, customer_name=names[r.id].customer_name,
                                  agent_name=names[r.id].agent_name, branch_name=names[r.id].branch_name,
                                  team_name=names[r.id].team_name) for r in rows]


async def partner_quotes(uow: UnitOfWork, agent: Agent, *, customer_id: UUID | None = None,
                         status: str | None = None, mine: bool = False, quote_id: UUID | None = None,
                         limit: int = 50) -> list[QuoteSummary]:
    rows = (await uow.execute(
        f"""
        select q.id, q.reference, {QUOTE_STATUS_SQL} as status, q.customer_id, q.currency, q.total_amount,
               q.valid_until, q.created_at, q.booking_id,
               (q.offer -> 'journeys' -> 0 ->> 'origin') || '→' || (q.offer -> 'journeys' -> 0 ->> 'destination')
                 || case when jsonb_array_length(q.offer -> 'journeys') > 1 then '→' ||
                    (q.offer -> 'journeys' -> -1 ->> 'destination') else '' end as route,
               cast(q.offer -> 'journeys' -> 0 ->> 'departure_at' as timestamptz) as departure_at
        from public.quotes q
        where q.partner_id = :pid
          and (cast(:cid as uuid) is null or q.customer_id = :cid)
          and (cast(:status as text) is null or {QUOTE_STATUS_SQL} = :status)
          and (not :mine or q.created_by_user_id = :uid)
          and (cast(:qid as uuid) is null or q.id = :qid)
        order by q.created_at desc limit :limit
        """,
        {"pid": agent.partner_id, "cid": customer_id, "status": status, "mine": mine, "uid": agent.user_id,
         "qid": quote_id, "limit": limit})).all()
    names = await _names(uow, "quotes", [r.id for r in rows])
    return [QuoteSummary(**r._mapping, customer_name=names[r.id].customer_name,
                         created_by_name=names[r.id].agent_name) for r in rows]
