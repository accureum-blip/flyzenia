"""A brand's own view of marketing channels: which channels advertise its storefront, its own on/off choice, and
its marketing report (blueprint P7, brand control).

A brand sees a channel when the channel's master switch is on and either staff set the channel for this brand or
the channel is open to brands (self-serve). Switching off always works; switching on needs self-serve or a staff
setting that is on. Staff switching a brand off cannot be overridden by the brand.
"""

from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound
from app.modules.marketing.channels import scope_decision
from app.modules.marketing.schemas import BrandChannelOut

SQL = """
    select c.id, c.code, c.name, c.kind, c.cpa_percent, c.brand_self_serve,
           (select bool_and(s.is_enabled) from public.marketing_channel_scopes s
             where s.channel_id = c.id and s.scope_type = 'tenant' and s.scope_value = :ts) as staff_on,
           b.opted_in,
           (select count(*) from public.marketing_attribution_events e where e.channel_id = c.id and e.tenant_id = :t
              and e.event_type = 'click' and e.occurred_at > now() - interval '30 days') as clicks_30d,
           (select count(*) from public.marketing_attribution_events e where e.channel_id = c.id and e.tenant_id = :t
              and e.event_type = 'booking' and e.occurred_at > now() - interval '30 days') as bookings_30d
    from public.marketing_channels c
    left join public.marketing_brand_choices b on b.channel_id = c.id and b.tenant_id = :t
    where c.is_enabled
"""
VISIBLE = """ and (c.brand_self_serve or exists (select 1 from public.marketing_channel_scopes s
                   where s.channel_id = c.id and s.scope_type = 'tenant' and s.scope_value = :ts))"""


def _out(r: Any, tenant_id: UUID) -> BrandChannelOut:
    scopes = [] if r.staff_on is None else [("tenant", str(tenant_id), bool(r.staff_on))]
    active = scope_decision(scopes, tenant_id, (), brand_choice=r.opted_in, self_serve=r.brand_self_serve) is None
    staff = None if r.staff_on is None else "on" if r.staff_on else "off"
    return BrandChannelOut(
        channel_id=r.id, code=r.code, name=r.name, kind=r.kind, cpa_percent=r.cpa_percent, active=active,
        staff_setting=staff, self_serve=r.brand_self_serve, brand_choice=r.opted_in,
        can_switch_on=staff != "off" and (staff == "on" or r.brand_self_serve),
        clicks_30d=r.clicks_30d, bookings_30d=r.bookings_30d)


async def list_channels(uow: UnitOfWork, tenant_id: UUID) -> list[BrandChannelOut]:
    async with uow.system():
        rows = (await uow.execute(SQL + VISIBLE + " order by c.name",
                                  {"t": tenant_id, "ts": str(tenant_id)})).all()
    return [_out(r, tenant_id) for r in rows]


async def set_choice(uow: UnitOfWork, tenant_id: UUID, channel_id: UUID, opted_in: bool | None) -> BrandChannelOut:
    assert uow.principal is not None
    params = {"t": tenant_id, "ts": str(tenant_id), "c": channel_id}
    async with uow.system():
        r = (await uow.execute(SQL + VISIBLE + " and c.id = :c", params)).first()
        if r is None:
            raise NotFound("Channel not found")
        current = _out(r, tenant_id)
        if opted_in and not current.can_switch_on:
            raise Conflict("This channel is not open to your brand; ask the platform to switch it on",
                           extra={"code": "not_self_serve"})
        if opted_in is None:
            await uow.execute("delete from public.marketing_brand_choices where channel_id = :c and tenant_id = :t",
                              params)
        else:
            await uow.execute(
                """insert into public.marketing_brand_choices (channel_id, tenant_id, opted_in, updated_by)
                   values (:c, :t, :o, :by)
                   on conflict (channel_id, tenant_id) do update set opted_in = excluded.opted_in,
                     updated_by = excluded.updated_by, updated_at = now()""",
                {**params, "o": opted_in, "by": uow.principal.user_id})
        new = (await uow.execute(SQL + " and c.id = :c", params)).one()
    await audit.record(uow, action="tenant.marketing_channel_choice", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, after={"channel": r.code, "opted_in": opted_in})
    return _out(new, tenant_id)
