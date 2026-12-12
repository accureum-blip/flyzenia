"""Marketing integrations API (blueprint P7): staff configuration and reports, the metasearch feed, click recording."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse, Response

from app.core.auth import CurrentPrincipal
from app.core.csvout import Format, csv_response
from app.core.db import Uow
from app.core.errors import Forbidden, Unprocessable
from app.core.idempotency import run_idempotent
from app.core.permissions import require_permission
from app.modules.marketing import attribution, brand, channels, feed, reports
from app.modules.marketing.schemas import (
    BrandChannelChoice,
    BrandChannelOut,
    BrandOut,
    CampaignIn,
    CampaignUpdate,
    ChannelDetail,
    ChannelIn,
    ChannelOut,
    ChannelSwitch,
    ChannelUpdate,
    ClickIn,
    ClickOut,
    EventOut,
    FeedResponse,
    FeedTokenCreated,
    LinkIn,
    LinkOut,
    ReportRow,
    ScopeIn,
)
from app.modules.search.schemas import FlightSearchRequest
from app.modules.whitelabel.brands import require_brand

admin_router = APIRouter(prefix="/v1/admin/marketing", tags=["marketing"])
public_router = APIRouter(tags=["marketing"])
brand_router = APIRouter(prefix="/v1/tenants/{tenant_id}/marketing", tags=["brand"])
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=255)]


# ==================================================================== staff ==
@admin_router.get("/channels", response_model=list[ChannelOut], summary="Marketing channels")
async def list_channels(principal: CurrentPrincipal, uow: Uow) -> list[ChannelOut]:
    await channels.require_marketing(uow)
    return await channels.list_channels(uow)


@admin_router.get("/brands", response_model=list[BrandOut], summary="Storefronts a channel can advertise")
async def list_brands(principal: CurrentPrincipal, uow: Uow) -> list[BrandOut]:
    await channels.require_marketing(uow)
    return await channels.brands(uow)


@admin_router.post("/channels", status_code=201, response_model=ChannelDetail,
                   summary="Add a channel (starts switched off, for no brand) (idempotent)")
async def create_channel(body: ChannelIn, request: Request, principal: CurrentPrincipal, uow: Uow,
                         idempotency_key: IdempotencyKey) -> JSONResponse:
    await channels.require_marketing(uow)

    async def handler() -> tuple[int, ChannelDetail]:
        return 201, await channels.create_channel(uow, body)

    return await run_idempotent(uow, request, scope="POST /v1/admin/marketing/channels", payload=body,
                                handler=handler)


@admin_router.get("/channels/{channel_id}", response_model=ChannelDetail, summary="Channel, scopes and campaigns")
async def get_channel(channel_id: UUID, principal: CurrentPrincipal, uow: Uow) -> ChannelDetail:
    await channels.require_marketing(uow)
    return await channels.get_channel(uow, channel_id)


@admin_router.patch("/channels/{channel_id}", response_model=ChannelDetail, summary="Edit channel settings")
async def update_channel(channel_id: UUID, body: ChannelUpdate, principal: CurrentPrincipal,
                         uow: Uow) -> ChannelDetail:
    await channels.require_marketing(uow)
    return await channels.update_channel(uow, channel_id, body)


@admin_router.put("/channels/{channel_id}/enabled", response_model=ChannelDetail,
                  summary="Master switch: on/off for the feed, deeplinks and campaign links")
async def switch_channel(channel_id: UUID, body: ChannelSwitch, principal: CurrentPrincipal,
                         uow: Uow) -> ChannelDetail:
    await channels.require_marketing(uow)
    return await channels.set_enabled(uow, channel_id, body.is_enabled)


@admin_router.post("/channels/{channel_id}/feed-token", response_model=FeedTokenCreated,
                   summary="Issue a new feed token (the old one stops working); shown once")
async def rotate_feed_token(channel_id: UUID, principal: CurrentPrincipal, uow: Uow) -> FeedTokenCreated:
    await channels.require_marketing(uow)
    return await channels.rotate_feed_token(uow, channel_id)


@admin_router.delete("/channels/{channel_id}/feed-token", response_model=ChannelDetail,
                     summary="Revoke the feed token")
async def revoke_feed_token(channel_id: UUID, principal: CurrentPrincipal, uow: Uow) -> ChannelDetail:
    await channels.require_marketing(uow)
    return await channels.revoke_feed_token(uow, channel_id)


@admin_router.put("/channels/{channel_id}/scopes", response_model=ChannelDetail,
                  summary="Switch the channel on/off for a brand or an airport")
async def set_scope(channel_id: UUID, body: ScopeIn, principal: CurrentPrincipal, uow: Uow) -> ChannelDetail:
    await channels.require_marketing(uow)
    return await channels.set_scope(uow, channel_id, body)


@admin_router.delete("/channels/{channel_id}/scopes/{scope_id}", response_model=ChannelDetail,
                     summary="Remove a scoped switch")
async def delete_scope(channel_id: UUID, scope_id: UUID, principal: CurrentPrincipal, uow: Uow) -> ChannelDetail:
    await channels.require_marketing(uow)
    return await channels.delete_scope(uow, channel_id, scope_id)


@admin_router.post("/channels/{channel_id}/campaigns", status_code=201, response_model=ChannelDetail,
                   summary="Add a campaign")
async def create_campaign(channel_id: UUID, body: CampaignIn, principal: CurrentPrincipal,
                          uow: Uow) -> ChannelDetail:
    await channels.require_marketing(uow)
    return await channels.create_campaign(uow, channel_id, body)


@admin_router.patch("/channels/{channel_id}/campaigns/{campaign_id}", response_model=ChannelDetail,
                    summary="Edit or pause a campaign")
async def update_campaign(channel_id: UUID, campaign_id: UUID, body: CampaignUpdate, principal: CurrentPrincipal,
                          uow: Uow) -> ChannelDetail:
    await channels.require_marketing(uow)
    return await channels.update_campaign(uow, channel_id, campaign_id, body)


@admin_router.post("/channels/{channel_id}/links", response_model=LinkOut,
                   summary="Create a signed campaign link to a brand's storefront")
async def make_link(channel_id: UUID, body: LinkIn, principal: CurrentPrincipal, uow: Uow) -> LinkOut:
    await channels.require_marketing(uow)
    return await channels.make_link(uow, channel_id, body)


async def _require_reports(uow: Uow) -> None:
    try:
        await require_permission(uow, channels.PERMISSION)
    except Forbidden:
        await require_permission(uow, "reports.read")


def _period(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    date_to = date_to or datetime.now(UTC).date()
    date_from = date_from or date_to - timedelta(days=29)
    if date_from > date_to or date_to - date_from > timedelta(days=366):
        raise Unprocessable("Choose a range of up to one year", extra={"code": "bad_range"})
    return date_from, date_to


@admin_router.get("/report", response_model=list[ReportRow],
                  summary="Clicks, bookings, conversions and cost by channel, campaign, brand or day")
async def report(principal: CurrentPrincipal, uow: Uow, group_by: reports.Group = "channel",
                 channel_id: UUID | None = None, currency: str | None = Query(None, pattern=r"^[A-Z]{3}$"),
                 date_from: date | None = Query(None, alias="from"), date_to: date | None = Query(None, alias="to"),
                 format: Format = "json"):
    await _require_reports(uow)
    rows = await reports.report(uow, group_by, *_period(date_from, date_to), currency=currency,
                                channel_id=channel_id)
    return csv_response(rows, f"marketing-by-{group_by}.csv", ReportRow) if format == "csv" else rows


@admin_router.get("/events", response_model=list[EventOut], summary="Recent attribution events")
async def list_events(principal: CurrentPrincipal, uow: Uow, channel_id: UUID | None = None,
                      event_type: Literal["click", "booking", "conversion", "cancellation"] | None = None,
                      date_from: date | None = Query(None, alias="from"),
                      date_to: date | None = Query(None, alias="to"), format: Format = "json"):
    await _require_reports(uow)
    rows = await reports.events(uow, *_period(date_from, date_to), channel_id=channel_id, event_type=event_type,
                                limit=5000 if format == "csv" else 200)
    return csv_response(rows, "marketing-events.csv", EventOut) if format == "csv" else rows


# ==================================================================== public ==
@public_router.get("/meta/v1/flights", response_model=FeedResponse,
                   responses={200: {"content": {"application/xml": {}}}},
                   summary="Metasearch feed: priced offers with deeplinks (X-Feed-Token); JSON or XML")
async def meta_flights(uow: Uow, search: Annotated[FlightSearchRequest, Query()],
                       x_feed_token: Annotated[str | None, Header()] = None,
                       site: Annotated[str | None, Query(max_length=253, description="Storefront domain")] = None,
                       currency: Annotated[str | None, Query(pattern=r"^[A-Z]{3}$")] = None,
                       campaign: Annotated[str | None, Query(max_length=40)] = None,
                       format: Annotated[Literal["json", "xml"], Query()] = "json"):
    result = await feed.flights(uow, x_feed_token, search, site=site, currency=currency, campaign=campaign)
    if format == "xml":
        return Response(feed.to_xml(result), media_type="application/xml")
    return result


# ==================================================================== brand ==
@brand_router.get("/channels", response_model=list[BrandChannelOut],
                  summary="Marketing channels that can advertise this storefront")
async def brand_channels(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[BrandChannelOut]:
    await require_brand(uow, tenant_id, staff_permission=channels.PERMISSION)
    return await brand.list_channels(uow, tenant_id)


@brand_router.put("/channels/{channel_id}", response_model=BrandChannelOut,
                  summary="Switch a channel on or off for this storefront (null: back to the platform setting)")
async def brand_channel_choice(tenant_id: UUID, channel_id: UUID, body: BrandChannelChoice,
                               principal: CurrentPrincipal, uow: Uow) -> BrandChannelOut:
    await require_brand(uow, tenant_id, staff_permission=channels.PERMISSION)
    return await brand.set_choice(uow, tenant_id, channel_id, body.opted_in)


@brand_router.get("/report", response_model=list[ReportRow],
                  summary="This storefront's clicks, bookings, conversions and cost by channel, campaign or day")
async def brand_report(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow,
                       group_by: Literal["channel", "campaign", "day"] = "channel",
                       currency: str | None = Query(None, pattern=r"^[A-Z]{3}$"),
                       date_from: date | None = Query(None, alias="from"),
                       date_to: date | None = Query(None, alias="to"), format: Format = "json"):
    t = await require_brand(uow, tenant_id, "reports.read", staff_permission="reports.read")
    rows = await reports.report(uow, group_by, *_period(date_from, date_to),
                                currency=currency or str(t.default_currency).strip(), tenant_id=tenant_id)
    return csv_response(rows, f"marketing-by-{group_by}.csv", ReportRow) if format == "csv" else rows


@public_router.post("/v1/marketing/clicks", response_model=ClickOut,
                    summary="Record a deeplink/campaign click (called by the storefront's /r/<token> route)")
async def record_click(body: ClickIn, request: Request, uow: Uow) -> ClickOut:
    return await attribution.record_click(uow, request, body)
