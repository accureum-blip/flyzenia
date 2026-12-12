"""Marketing report: clicks → bookings → conversions (ticketed) and cost, by channel, campaign, brand or day.

Counts include every currency. Amounts (booked, converted, cost) are shown in one currency, by default the
platform's: amounts in other currencies are converted at the latest exchange rate. Events in a currency with no rate
are counted but left out of the amounts (`unconverted` says how many).
"""

from datetime import date
from typing import Literal
from uuid import UUID

from app.core.db import UnitOfWork
from app.modules.marketing.schemas import EventOut, ReportRow

Group = Literal["channel", "campaign", "tenant", "day"]

_KEYS: dict[str, tuple[str, str]] = {
    "channel": ("c.id::text", "c.name"),
    "campaign": ("coalesce(k.id::text, 'none')", "coalesce(c.name || ' / ' || k.name, c.name || ' / (no campaign)')"),
    "tenant": ("t.id::text", "t.name"),
    "day": ("to_char(e.occurred_at at time zone 'UTC', 'YYYY-MM-DD')",
            "to_char(e.occurred_at at time zone 'UTC', 'YYYY-MM-DD')"),
}


async def platform_currency(uow: UnitOfWork) -> str:
    async with uow.system():
        cur = (await uow.execute(
            "select default_currency from public.tenants where kind = 'platform' order by created_at limit 1"
        )).scalar_one()
    return str(cur).strip()


async def report(uow: UnitOfWork, group_by: Group, date_from: date, date_to: date, *, currency: str | None = None,
                 channel_id: UUID | None = None, tenant_id: UUID | None = None) -> list[ReportRow]:
    currency = currency or await platform_currency(uow)
    key, label = _KEYS[group_by]
    async with uow.system():
        rows = (await uow.execute(
            f"""
            select {key} as key, {label} as label,
                   count(*) filter (where e.event_type = 'click') as clicks,
                   count(*) filter (where e.event_type = 'booking') as bookings,
                   count(*) filter (where e.event_type = 'conversion') as conversions,
                   count(*) filter (where e.event_type = 'cancellation') as cancellations,
                   round(coalesce(sum(e.amount * fx.rate) filter (where e.event_type = 'booking'), 0), 2)
                     as booked_amount,
                   round(coalesce(sum(e.amount * fx.rate) filter (where e.event_type = 'conversion'), 0), 2)
                     as converted_amount,
                   round(coalesce(sum(e.cost * fx.rate) filter (where e.event_type = 'conversion'), 0), 2) as cost,
                   count(*) filter (where e.amount is not null and e.event_type <> 'click' and fx.rate is null)
                     as unconverted
            from public.marketing_attribution_events e
            join public.marketing_channels c on c.id = e.channel_id
            join public.tenants t on t.id = e.tenant_id
            left join public.marketing_campaigns k on k.id = e.campaign_id
            left join lateral (
              select case when trim(e.currency) = :cur then 1::numeric else (
                select r.rate from public.fx_rates r where trim(r.base) = trim(e.currency) and trim(r.quote) = :cur
                  and r.valid_from <= now() order by r.valid_from desc limit 1) end as rate) fx on true
            where e.occurred_at >= :from and e.occurred_at < (cast(:to as date) + 1)
              and (cast(:channel as uuid) is null or e.channel_id = :channel)
              and (cast(:tenant as uuid) is null or e.tenant_id = :tenant)
            group by 1, 2
            order by {"1" if group_by == "day" else "3 desc, 2"}
            """,
            {"cur": currency, "from": date_from, "to": date_to, "channel": channel_id,
             "tenant": tenant_id})).mappings().all()
    return [ReportRow(**r, currency=currency,
                      conversion_rate=round(r["bookings"] / r["clicks"], 4) if r["clicks"] else None)
            for r in rows]


async def events(uow: UnitOfWork, date_from: date, date_to: date, *, channel_id: UUID | None = None,
                 event_type: str | None = None, limit: int = 200) -> list[EventOut]:
    async with uow.system():
        rows = (await uow.execute(
            """select e.id, e.event_type, c.code as channel_code, k.code as campaign_code, t.code as tenant_code,
                      b.reference as booking_reference, e.currency, e.amount, e.cost, e.landing_path, e.occurred_at
               from public.marketing_attribution_events e
               join public.marketing_channels c on c.id = e.channel_id
               join public.tenants t on t.id = e.tenant_id
               left join public.marketing_campaigns k on k.id = e.campaign_id
               left join public.bookings b on b.id = e.booking_id
               where e.occurred_at >= :from and e.occurred_at < (cast(:to as date) + 1)
                 and (cast(:channel as uuid) is null or e.channel_id = :channel)
                 and (cast(:type as text) is null or e.event_type = :type)
               order by e.occurred_at desc limit :limit""",
            {"from": date_from, "to": date_to, "channel": channel_id, "type": event_type,
             "limit": limit})).mappings().all()
    return [EventOut(**r) for r in rows]
