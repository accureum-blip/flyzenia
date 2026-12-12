"""Metasearch feed (blueprint P7): `GET /meta/v1/flights` for metasearch partners.

The partner authenticates with its channel's feed token (X-Feed-Token). Offers are priced exactly as an anonymous
shopper on the chosen storefront would see them (same tenant, channel, currency and pricing rules), so the price
shown on the partner's site is the price on landing. Each offer carries a signed deeplink to the storefront.

Checks, in order: token → channel master switch → brand switched on for the channel → route not excluded by an
airport switch → per-channel rate limit. Inventory providers are not involved in any of these decisions.
"""

import hmac
import re
import time
from typing import Any
from uuid import UUID
from xml.etree import ElementTree as ET

from app.core import ratelimit
from app.core.db import UnitOfWork
from app.core.errors import Forbidden, NotFound, Unauthenticated, Unprocessable
from app.modules.marketing import channels, links
from app.modules.marketing.schemas import FeedOffer, FeedResponse
from app.modules.sales.context import storefront_context
from app.modules.search import service as search_service
from app.modules.search.schemas import FlightSearchRequest
from app.modules.whitelabel.brands import storefront_url

FEED_TOKEN_HEADER = "X-Feed-Token"  # noqa: S105 (a header name)
LINK_DAYS = 30   # a deeplink keeps working (falling back to a fresh search) this long after the feed response
TOKEN_RE = re.compile(r"^(mkt_[a-z0-9]{8})_[A-Za-z0-9_-]{32,64}$")


async def authenticate(uow: UnitOfWork, token: str | None) -> Any:
    invalid = Unauthenticated(f"Send a valid feed token in the {FEED_TOKEN_HEADER} header",
                              extra={"code": "invalid_feed_token"})
    match = TOKEN_RE.match(token or "")
    if token is None or match is None:
        raise invalid
    async with uow.system():
        row = (await uow.execute(
            """select id, code, is_enabled, feed_token_hash, feed_requests_per_minute, max_offers
               from public.marketing_channels where feed_token_prefix = :p""", {"p": match.group(1)})).first()
    if row is None or not hmac.compare_digest(row.feed_token_hash, channels.hash_token(token)):
        raise invalid
    if not row.is_enabled:
        raise Forbidden("This marketing channel is switched off", extra={"code": "channel_disabled"})
    return row


async def _campaign(uow: UnitOfWork, channel_id: UUID, code: str | None) -> UUID | None:
    if not code:
        return None
    async with uow.system():
        row = (await uow.execute(
            "select id, is_active, starts_on, ends_on from public.marketing_campaigns "
            "where channel_id = :c and code = :k", {"c": channel_id, "k": code})).first()
    if row is None or not channels.campaign_running(row):
        raise Unprocessable("Unknown or inactive campaign", extra={"code": "unknown_campaign"})
    return row.id


async def flights(uow: UnitOfWork, token: str | None, req: FlightSearchRequest, *, site: str | None,
                  currency: str | None, campaign: str | None) -> FeedResponse:
    channel = await authenticate(uow, token)
    await ratelimit.enforce("meta_feed", str(channel.id), limit=channel.feed_requests_per_minute, window_seconds=60)
    host = (site or "").strip().lower() or await _platform_domain(uow)
    ctx = await storefront_context(uow, host, currency)
    reason = await channels.check_scopes(uow, channel.id, ctx.tenant_id, (req.origin, req.destination))
    if reason in ("brand_not_enabled", "brand_opted_out"):
        raise Forbidden("This channel is not switched on for this site", extra={"code": reason})
    if reason == "route_excluded":
        raise Forbidden("This route is not offered on this channel", extra={"code": reason})
    campaign_id = await _campaign(uow, channel.id, campaign)

    result = await search_service.search_flights(uow, ctx, req, marketing_channel_id=channel.id)
    base = storefront_url(host)
    offers = []
    for o in result.offers[: channel.max_offers]:
        token_ = links.sign({"u": "link", "c": str(channel.id), "k": str(campaign_id) if campaign_id else None,
                             "t": str(ctx.tenant_id), "o": str(o.id), "m": result.currency,
                             "q": req.model_dump(mode="json"),
                             "x": int(o.expires_at.timestamp()), "e": int(time.time()) + LINK_DAYS * 86400})
        offers.append(FeedOffer(**o.model_dump(), deeplink=f"{base}/r/{token_}"))
    return FeedResponse(channel=channel.code, site=host, currency=result.currency, search_id=result.search_id,
                        offers=offers)


async def _platform_domain(uow: UnitOfWork) -> str:
    async with uow.system():
        domain = (await uow.execute(
            """select d.domain::text from public.tenant_domains d join public.tenants t on t.id = d.tenant_id
               where t.kind = 'platform' and d.is_primary and d.status = 'verified'
               order by t.created_at limit 1""")).scalar_one_or_none()
    if domain is None:
        raise NotFound("No storefront is configured")
    return str(domain)


def _xml(parent: ET.Element, name: str, value: Any) -> None:
    """Pydantic data as nested elements; lists repeat the element named after the list's singular."""
    if isinstance(value, dict):
        el = ET.SubElement(parent, name)
        for k, v in value.items():
            _xml(el, k, v)
    elif isinstance(value, list):
        el = ET.SubElement(parent, name)
        item = name[:-1] if name.endswith("s") else "item"
        for v in value:
            _xml(el, item, v)
    elif value is not None:
        ET.SubElement(parent, name).text = str(value).lower() if isinstance(value, bool) else str(value)


def to_xml(result: FeedResponse) -> bytes:
    """The feed as XML (for partners that only take XML price feeds): the JSON structure as elements."""
    root = ET.Element("feed", {"version": "1"})
    for k, v in result.model_dump(mode="json").items():
        _xml(root, k, v)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
