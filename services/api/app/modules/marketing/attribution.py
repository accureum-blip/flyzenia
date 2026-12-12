"""Clicks and last-click attribution (blueprint P7 "attribution events").

1. A visitor follows a deeplink or campaign link to the storefront's `/r/<token>`. The storefront server posts the
   token here (POST /v1/marketing/clicks); we record a `click` event and answer with where to send the visitor and a
   signed attribution token, which the storefront keeps in the `fz_attr` cookie for the channel's attribution window.
2. When that shopper books on the same brand (B2C / white-label), the storefront forwards the cookie as
   `X-Attribution`; the booking is credited to the click's channel and campaign and a `booking` event is recorded.
   A later click replaces the cookie, so the last click wins.
3. Ticketing and cancellation of attributed bookings are recorded by a database trigger (`conversion` with the
   channel's CPA cost, `cancellation`).

A click is still redirected when it can't be attributed (channel or brand switched off, link for another brand,
too many clicks on one link or from one visitor): the visitor always lands somewhere useful.
"""

import hashlib
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from fastapi import Request

from app.core import ratelimit
from app.core.config import get_settings
from app.core.db import UnitOfWork
from app.core.errors import Forbidden, NotFound, TooManyRequests
from app.core.logging import get_logger
from app.core.runtime import runtime
from app.modules.marketing import channels, links
from app.modules.marketing.schemas import ClickIn, ClickOut
from app.modules.sales.context import SalesContext, storefront_context, storefront_host
from app.modules.search.offers import load_offer

log = get_logger(__name__)
ATTRIBUTION_HEADER = "x-attribution"
SEARCH_FIELDS = ("origin", "destination", "departure_date", "return_date", "adults", "children", "infants", "cabin")


def landing_path(payload: dict[str, Any], offer_live: bool) -> str:
    """Where a link sends the visitor: the offer, else a fresh search for the same trip, else the link's page."""
    if payload.get("o") and offer_live:
        return f"/book/{payload['o']}"
    q = payload.get("q")
    if isinstance(q, dict) and q.get("origin") and q.get("destination") and q.get("departure_date"):
        return "/flights?" + urlencode({k: q[k] for k in SEARCH_FIELDS if q.get(k) not in (None, "")})
    path = payload.get("p")
    return path if isinstance(path, str) and path.startswith("/") and not path.startswith("//") else "/"


def _not_recorded(redirect: str, currency: str | None = None) -> ClickOut:
    return ClickOut(recorded=False, click_id=None, attribution=None, max_age_seconds=0, redirect=redirect,
                    currency=currency)


async def record_click(uow: UnitOfWork, request: Request, body: ClickIn) -> ClickOut:
    payload = links.verify(body.token, "link")
    host = storefront_host(request)
    if payload is None or not host:
        return _not_recorded("/")
    try:
        ctx = await storefront_context(uow, host)
    except (NotFound, Forbidden):
        return _not_recorded("/")
    if str(ctx.tenant_id) != payload.get("t"):
        return _not_recorded("/")

    offer_live = False
    if payload.get("o"):
        try:
            await load_offer(runtime().redis, UUID(payload["o"]), ctx)
            offer_live = True
        except (NotFound, ValueError):
            offer_live = False
    redirect = landing_path(payload, offer_live)
    currency = payload.get("m") if isinstance(payload.get("m"), str) else None

    channel_id = UUID(payload["c"])
    async with uow.system():
        channel = (await uow.execute(
            "select id, is_enabled, attribution_days from public.marketing_channels where id = :id",
            {"id": channel_id})).first()
    raw_q = payload.get("q")
    q: dict[str, Any] = raw_q if isinstance(raw_q, dict) else {}
    airports = tuple(a for a in (q.get("origin"), q.get("destination")) if a)
    if channel is None or not channel.is_enabled or await channels.check_scopes(uow, channel_id, ctx.tenant_id,
                                                                                 airports):
        return _not_recorded(redirect, currency)
    settings = get_settings()
    try:
        await ratelimit.enforce("mkt_click", hashlib.sha256(body.token.encode()).hexdigest()[:32],
                                limit=settings.marketing_clicks_per_minute, window_seconds=60)
        if body.visitor_ip:   # one visitor clicking many links of a channel (click spam / cost inflation)
            await ratelimit.enforce("mkt_visitor", f"{channel_id}:{links.hash_ip(body.visitor_ip)}"[:120],
                                    limit=settings.marketing_visitor_clicks_per_hour, window_seconds=3600)
    except TooManyRequests:
        log.warning("marketing_click_flood", channel=str(channel_id))
        return _not_recorded(redirect, currency)

    campaign_id = None
    if payload.get("k"):
        async with uow.system():
            campaign = (await uow.execute(
                "select id, is_active, starts_on, ends_on from public.marketing_campaigns "
                "where id = :id and channel_id = :c", {"id": payload["k"], "c": channel_id})).first()
        campaign_id = campaign.id if campaign is not None and channels.campaign_running(campaign) else None

    async with uow.system():
        click_id: UUID = (await uow.execute(
            """insert into public.marketing_attribution_events
                 (event_type, channel_id, campaign_id, tenant_id, offer_id, landing_path, ip_hash, user_agent)
               values ('click', :c, :k, :t, :o, :path, :ip, :ua) returning id""",
            {"c": channel_id, "k": campaign_id, "t": ctx.tenant_id, "o": payload.get("o"), "path": redirect[:300],
             "ip": links.hash_ip(body.visitor_ip), "ua": body.user_agent})).scalar_one()
    max_age = int(timedelta(days=channel.attribution_days).total_seconds())
    attribution = links.sign({"u": "click", "a": str(click_id), "t": str(ctx.tenant_id),
                              "e": int(time.time()) + max_age})
    return ClickOut(recorded=True, click_id=click_id, attribution=attribution, max_age_seconds=max_age,
                    redirect=redirect, currency=currency)


async def attribute_booking(uow: UnitOfWork, ctx: SalesContext, booking_id: UUID, token: str | None) -> UUID | None:
    """Credit a new storefront booking to the shopper's last click, if it is for this brand and still in its window.
    Returns the channel id (None when not attributed). Never fails the booking."""
    if not token or ctx.channel not in ("b2c", "white_label"):
        return None
    payload = links.verify(token, "click")
    if payload is None or payload.get("t") != str(ctx.tenant_id):
        return None
    try:
        click_id = UUID(str(payload.get("a")))
    except ValueError:
        return None
    async with uow.system():
        click = (await uow.execute(
            """select e.id, e.channel_id, e.campaign_id, e.occurred_at, c.attribution_days
               from public.marketing_attribution_events e join public.marketing_channels c on c.id = e.channel_id
               where e.id = :id and e.event_type = 'click' and e.tenant_id = :t""",
            {"id": click_id, "t": ctx.tenant_id})).first()
        if click is None or click.occurred_at + timedelta(days=click.attribution_days) < datetime.now(UTC):
            return None
        booking = (await uow.execute(
            """update public.bookings set marketing_channel_id = :c, marketing_campaign_id = :k, marketing_click_id = :e
               where id = :b and marketing_click_id is null returning currency, total_amount""",
            {"c": click.channel_id, "k": click.campaign_id, "e": click.id, "b": booking_id})).first()
        if booking is None:
            return None
        await uow.execute(
            """insert into public.marketing_attribution_events
                 (event_type, channel_id, campaign_id, tenant_id, click_id, booking_id, currency, amount)
               values ('booking', :c, :k, :t, :e, :b, :cur, :amt)""",
            {"c": click.channel_id, "k": click.campaign_id, "t": ctx.tenant_id, "e": click.id, "b": booking_id,
             "cur": booking.currency, "amt": booking.total_amount})
    return click.channel_id
