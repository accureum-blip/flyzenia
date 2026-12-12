"""Marketing channels (metasearch, affiliates, campaigns): master switch, scoped switches, campaigns, feed tokens and
campaign links. Staff with marketing.manage only.

Channels are deliberately independent of inventory providers: switching a metasearch partner off never touches
supplier routing, and switching a supplier off never touches a channel (it only changes which offers exist).
"""

import hashlib
import secrets
import time
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.permissions import require_permission
from app.modules.marketing import links
from app.modules.marketing.schemas import (
    BrandOut,
    CampaignIn,
    CampaignOut,
    CampaignUpdate,
    ChannelDetail,
    ChannelIn,
    ChannelOut,
    ChannelUpdate,
    FeedTokenCreated,
    LinkIn,
    LinkOut,
    ScopeIn,
    ScopeOut,
)
from app.modules.whitelabel.brands import storefront_url

PERMISSION = "marketing.manage"
_TOKEN_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"  # noqa: S105


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def generate_feed_token() -> tuple[str, str, str]:
    """(token, prefix, hash). Tokens look like `mkt_ab12cd34_<secret>`; only the hash is stored."""
    prefix = "mkt_" + "".join(secrets.choice(_TOKEN_ALPHABET) for _ in range(8))
    token = f"{prefix}_{secrets.token_urlsafe(32)}"
    return token, prefix, hash_token(token)


async def require_marketing(uow: UnitOfWork) -> None:
    await require_permission(uow, PERMISSION)


_CHANNEL_SQL = """
    select c.id, c.code, c.name, c.kind, c.is_enabled, c.feed_token_prefix, c.feed_requests_per_minute, c.max_offers,
           c.cpa_percent, c.attribution_days, c.notes, c.brand_self_serve, c.created_at, c.updated_at,
           (select count(*) from public.marketing_attribution_events e where e.channel_id = c.id
              and e.event_type = 'click' and e.occurred_at > now() - interval '30 days') as clicks_30d,
           (select count(*) from public.marketing_attribution_events e where e.channel_id = c.id
              and e.event_type = 'booking' and e.occurred_at > now() - interval '30 days') as bookings_30d
    from public.marketing_channels c
"""


async def list_channels(uow: UnitOfWork) -> list[ChannelOut]:
    async with uow.system():
        rows = (await uow.execute(_CHANNEL_SQL + " order by c.name")).mappings().all()
    return [ChannelOut(**r) for r in rows]


async def get_channel(uow: UnitOfWork, channel_id: UUID) -> ChannelDetail:
    async with uow.system():
        row = (await uow.execute(_CHANNEL_SQL + " where c.id = :id", {"id": channel_id})).mappings().first()
        if row is None:
            raise NotFound("Marketing channel not found")
        scopes = (await uow.execute(
            """select s.id, s.scope_type, s.scope_value, s.is_enabled, s.created_at, t.name as label
               from public.marketing_channel_scopes s
               left join public.tenants t on s.scope_type = 'tenant' and t.id::text = s.scope_value
               where s.channel_id = :id order by s.scope_type, label nulls last, s.scope_value""",
            {"id": channel_id})).mappings().all()
        campaigns = (await uow.execute(
            "select * from public.marketing_campaigns where channel_id = :id order by created_at desc",
            {"id": channel_id})).mappings().all()
    return ChannelDetail(**row, scopes=[ScopeOut(**s) for s in scopes],
                         campaigns=[CampaignOut(**c) for c in campaigns])


async def create_channel(uow: UnitOfWork, body: ChannelIn) -> ChannelDetail:
    assert uow.principal is not None
    async with uow.system():
        if (await uow.execute("select 1 from public.marketing_channels where code = :c", {"c": body.code})).first():
            raise Conflict("A channel with this code exists", extra={"code": "duplicate_code"})
        channel_id = (await uow.execute(
            """insert into public.marketing_channels
                 (code, name, kind, cpa_percent, attribution_days, feed_requests_per_minute, max_offers, notes,
                  created_by)
               values (:code, :name, :kind, :cpa_percent, :attribution_days, :feed_requests_per_minute, :max_offers,
                       :notes, :by)
               returning id""", {**body.model_dump(), "by": uow.principal.user_id})).scalar_one()
    await audit.record(uow, action="marketing.channel_created", resource_type="marketing_channel",
                       resource_id=channel_id, after=body.model_dump(mode="json"))
    return await get_channel(uow, channel_id)


async def update_channel(uow: UnitOfWork, channel_id: UUID, body: ChannelUpdate) -> ChannelDetail:
    before = await get_channel(uow, channel_id)
    changes = body.model_dump(exclude_unset=True)
    if changes:
        sets = ", ".join(f"{k} = :{k}" for k in changes)
        async with uow.system():
            await uow.execute(f"update public.marketing_channels set {sets} where id = :id",
                              {**changes, "id": channel_id})
        await audit.record(uow, action="marketing.channel_updated", resource_type="marketing_channel",
                           resource_id=channel_id,
                           before={k: _json(getattr(before, k)) for k in changes},
                           after={k: _json(v) for k, v in changes.items()})
    return await get_channel(uow, channel_id)


def _json(v: Any) -> Any:
    return str(v) if v is not None and not isinstance(v, bool | int | str) else v


async def set_enabled(uow: UnitOfWork, channel_id: UUID, enabled: bool) -> ChannelDetail:
    """The master switch: off stops the feed, deeplinks and campaign links of the channel at once."""
    before = await get_channel(uow, channel_id)
    if before.is_enabled != enabled:
        async with uow.system():
            await uow.execute("update public.marketing_channels set is_enabled = :e where id = :id",
                              {"e": enabled, "id": channel_id})
        await audit.record(uow, action="marketing.channel_enabled" if enabled else "marketing.channel_disabled",
                           resource_type="marketing_channel", resource_id=channel_id,
                           before={"is_enabled": before.is_enabled}, after={"is_enabled": enabled})
    return await get_channel(uow, channel_id)


async def rotate_feed_token(uow: UnitOfWork, channel_id: UUID) -> FeedTokenCreated:
    await get_channel(uow, channel_id)
    token, prefix, digest = generate_feed_token()
    async with uow.system():
        await uow.execute(
            "update public.marketing_channels set feed_token_prefix = :p, feed_token_hash = :h where id = :id",
            {"p": prefix, "h": digest, "id": channel_id})
    await audit.record(uow, action="marketing.feed_token_rotated", resource_type="marketing_channel",
                       resource_id=channel_id, after={"prefix": prefix})
    return FeedTokenCreated(channel=await get_channel(uow, channel_id), feed_token=token)


async def revoke_feed_token(uow: UnitOfWork, channel_id: UUID) -> ChannelDetail:
    await get_channel(uow, channel_id)
    async with uow.system():
        await uow.execute(
            "update public.marketing_channels set feed_token_prefix = null, feed_token_hash = null where id = :id",
            {"id": channel_id})
    await audit.record(uow, action="marketing.feed_token_revoked", resource_type="marketing_channel",
                       resource_id=channel_id)
    return await get_channel(uow, channel_id)


# ------------------------------------------------------------------ scopes --
async def set_scope(uow: UnitOfWork, channel_id: UUID, body: ScopeIn) -> ChannelDetail:
    assert uow.principal is not None
    await get_channel(uow, channel_id)
    async with uow.system():
        if body.scope_type == "tenant":
            tenant = (await uow.execute("select 1 from public.tenants where id = :id",
                                        {"id": body.scope_value})).first()
            if tenant is None:
                raise Unprocessable("Unknown brand", extra={"code": "unknown_tenant"})
        await uow.execute(
            """insert into public.marketing_channel_scopes (channel_id, scope_type, scope_value, is_enabled, created_by)
               values (:c, :t, :v, :e, :by)
               on conflict (channel_id, scope_type, scope_value) do update set is_enabled = excluded.is_enabled""",
            {"c": channel_id, "t": body.scope_type, "v": body.scope_value, "e": body.is_enabled,
             "by": uow.principal.user_id})
    await audit.record(uow, action="marketing.scope_set", resource_type="marketing_channel", resource_id=channel_id,
                       after=body.model_dump())
    return await get_channel(uow, channel_id)


async def delete_scope(uow: UnitOfWork, channel_id: UUID, scope_id: UUID) -> ChannelDetail:
    async with uow.system():
        row = (await uow.execute(
            "delete from public.marketing_channel_scopes where id = :s and channel_id = :c "
            "returning scope_type, scope_value, is_enabled", {"s": scope_id, "c": channel_id})).first()
    if row is None:
        raise NotFound("Scope not found")
    await audit.record(uow, action="marketing.scope_removed", resource_type="marketing_channel",
                       resource_id=channel_id, before=dict(row._mapping))
    return await get_channel(uow, channel_id)


def scope_decision(scopes: list[tuple[str, str, bool]], tenant_id: UUID, airports: tuple[str, ...], *,
                   brand_choice: bool | None = None, self_serve: bool = False) -> str | None:
    """None if the channel may serve this brand and route, else the reason code.

    The brand must be switched on explicitly: by staff, or by the brand itself when the channel is open to brands
    (self-serve). A brand that switched the channel off is never served, and nor is one staff switched off. Any
    airport switched off excludes the route."""
    tenant_on = [on for t, v, on in scopes if t == "tenant" and v == str(tenant_id)]
    if brand_choice is False:
        return "brand_opted_out"
    if tenant_on and not all(tenant_on):
        return "brand_not_enabled"
    if not tenant_on and not (self_serve and brand_choice):
        return "brand_not_enabled"
    if any(t == "airport" and v in airports and not on for t, v, on in scopes):
        return "route_excluded"
    return None


async def check_scopes(uow: UnitOfWork, channel_id: UUID, tenant_id: UUID, airports: tuple[str, ...]) -> str | None:
    async with uow.system():
        rows = (await uow.execute(
            "select scope_type, scope_value, is_enabled from public.marketing_channel_scopes where channel_id = :c",
            {"c": channel_id})).all()
        brand = (await uow.execute(
            """select c.brand_self_serve, b.opted_in from public.marketing_channels c
               left join public.marketing_brand_choices b on b.channel_id = c.id and b.tenant_id = :t
               where c.id = :c""", {"c": channel_id, "t": tenant_id})).first()
    return scope_decision([(r.scope_type, r.scope_value, r.is_enabled) for r in rows], tenant_id, airports,
                          brand_choice=brand.opted_in if brand else None,
                          self_serve=bool(brand and brand.brand_self_serve))


# --------------------------------------------------------------- campaigns --
async def create_campaign(uow: UnitOfWork, channel_id: UUID, body: CampaignIn) -> ChannelDetail:
    assert uow.principal is not None
    await get_channel(uow, channel_id)
    async with uow.system():
        if (await uow.execute("select 1 from public.marketing_campaigns where channel_id = :c and code = :k",
                              {"c": channel_id, "k": body.code})).first():
            raise Conflict("This channel already has a campaign with this code", extra={"code": "duplicate_code"})
        campaign_id = (await uow.execute(
            """insert into public.marketing_campaigns (channel_id, code, name, starts_on, ends_on, created_by)
               values (:c, :code, :name, :starts_on, :ends_on, :by) returning id""",
            {"c": channel_id, **body.model_dump(), "by": uow.principal.user_id})).scalar_one()
    await audit.record(uow, action="marketing.campaign_created", resource_type="marketing_campaign",
                       resource_id=campaign_id, after=body.model_dump(mode="json"))
    return await get_channel(uow, channel_id)


async def update_campaign(uow: UnitOfWork, channel_id: UUID, campaign_id: UUID, body: CampaignUpdate) -> ChannelDetail:
    changes = body.model_dump(exclude_unset=True)
    async with uow.system():
        row = (await uow.execute("select * from public.marketing_campaigns where id = :id and channel_id = :c",
                                 {"id": campaign_id, "c": channel_id})).mappings().first()
        if row is None:
            raise NotFound("Campaign not found")
        merged = {**row, **changes}
        if merged["starts_on"] and merged["ends_on"] and merged["ends_on"] < merged["starts_on"]:
            raise Unprocessable("ends_on is before starts_on")
        if changes:
            sets = ", ".join(f"{k} = :{k}" for k in changes)
            await uow.execute(f"update public.marketing_campaigns set {sets} where id = :id",
                              {**changes, "id": campaign_id})
    if changes:
        await audit.record(uow, action="marketing.campaign_updated", resource_type="marketing_campaign",
                           resource_id=campaign_id, after={k: _json(v) for k, v in changes.items()})
    return await get_channel(uow, channel_id)


def campaign_running(row: Any, today: date | None = None) -> bool:
    today = today or datetime.now(UTC).date()
    return bool(row.is_active and (row.starts_on is None or row.starts_on <= today)
                and (row.ends_on is None or row.ends_on >= today))


# ------------------------------------------------------------------ brands --
async def brands(uow: UnitOfWork) -> list[BrandOut]:
    """Storefronts a channel can be switched on for: active brands with a live primary domain."""
    async with uow.system():
        rows = (await uow.execute(
            """select t.id, t.code, t.name, t.kind::text as kind, d.domain::text as domain
               from public.tenants t join public.tenant_domains d on d.tenant_id = t.id and d.is_primary
               where t.status = 'active' and d.status = 'verified' order by t.kind, t.name""")).mappings().all()
    return [BrandOut(**r) for r in rows]


# ------------------------------------------------------------------- links --
async def primary_domain(uow: UnitOfWork, tenant_id: UUID) -> str | None:
    async with uow.system():
        return (await uow.execute(
            """select d.domain::text from public.tenant_domains d join public.tenants t on t.id = d.tenant_id
               where d.tenant_id = :t and d.is_primary and d.status = 'verified' and t.status = 'active'""",
            {"t": tenant_id})).scalar_one_or_none()


async def make_link(uow: UnitOfWork, channel_id: UUID, body: LinkIn) -> LinkOut:
    """A signed campaign link (no expiry) to a storefront page or search. It works while the channel and the brand
    stay switched on; clicks after that still land on the page but are not attributed."""
    channel = await get_channel(uow, channel_id)
    if body.campaign_id and body.campaign_id not in {c.id for c in channel.campaigns}:
        raise Unprocessable("The campaign belongs to another channel", extra={"code": "unknown_campaign"})
    if await check_scopes(uow, channel_id, body.tenant_id, ()) == "brand_not_enabled":
        raise Unprocessable("Switch the brand on for this channel first", extra={"code": "brand_not_enabled"})
    domain = await primary_domain(uow, body.tenant_id)
    if domain is None:
        raise Unprocessable("The brand has no live storefront domain", extra={"code": "no_storefront"})
    criteria = None
    if body.origin or body.destination or body.departure_date:
        if not (body.origin and body.destination and body.departure_date):
            raise Unprocessable("A search link needs origin, destination and departure_date")
        criteria = {"origin": body.origin, "destination": body.destination,
                    "departure_date": body.departure_date.isoformat(),
                    "return_date": body.return_date.isoformat() if body.return_date else None}
        criteria = {k: v for k, v in criteria.items() if v}
    token = links.sign({"u": "link", "c": str(channel_id), "k": str(body.campaign_id) if body.campaign_id else None,
                        "t": str(body.tenant_id), "q": criteria, "p": None if criteria else body.path,
                        "i": int(time.time())})
    await audit.record(uow, action="marketing.link_created", resource_type="marketing_channel", resource_id=channel_id,
                       after=body.model_dump(mode="json"))
    return LinkOut(url=f"{storefront_url(domain)}/r/{token}", tenant_id=body.tenant_id, campaign_id=body.campaign_id)
