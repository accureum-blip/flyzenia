"""Supplier webhooks for airline schedule changes, and accepting changes.

POST /v1/webhooks/suppliers/{provider_code}: signed by the supplier (each adapter checks its own scheme with the
connection's webhook secret). Each event is processed once; events we cannot use are answered 200 and recorded as
ignored so the supplier does not retry them. Bad signatures get 401; a connection without webhook support, 404.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from app.core.auth import CurrentPrincipal
from app.core.db import Uow
from app.core.errors import AppError, NotFound, Unauthenticated
from app.core.logging import get_logger
from app.core.permissions import require_permission_anywhere
from app.core.runtime import runtime
from app.modules.bookings import queries
from app.modules.bookings.schemas import BookingOut
from app.modules.provider_routing.service import provider_by_code
from app.modules.schedule_changes import service
from app.suppliers.base import SupplierError, WebhookRejected, supports_schedule_changes
from app.suppliers.registry import build_provider

webhook_router = APIRouter(prefix="/v1/webhooks/suppliers", tags=["webhooks"])
router = APIRouter(tags=["bookings"])
log = get_logger(__name__)


class WebhookAck(BaseModel):
    status: str
    detail: str | None = None


@webhook_router.post("/{provider_code}", response_model=WebhookAck,
                     summary="Supplier events: airline schedule changes (Duffel)")
async def supplier_event(provider_code: str, request: Request, uow: Uow) -> WebhookAck:
    import json

    config = await provider_by_code(uow, provider_code)
    if config is None:
        raise NotFound("Not found")
    provider = build_provider(config.adapter, config.code, runtime().redis, config.settings, config.secrets)
    if not supports_schedule_changes(provider):
        raise NotFound("Not found")
    body = await request.body()
    try:
        event = provider.parse_webhook(dict(request.headers), body)  # type: ignore[attr-defined]
    except WebhookRejected as exc:
        log.warning("supplier_webhook_rejected", provider=provider_code, reason=str(exc))
        raise Unauthenticated("Bad or missing webhook signature") from exc
    try:
        payload = json.loads(body)
    except ValueError:
        payload = {}
    async with uow.system():
        fresh = (await uow.execute(
            """insert into public.supplier_webhook_events (provider_id, event_id, event_type, payload)
               values (:p, :e, :t, cast(:body as jsonb)) on conflict (provider_id, event_id) do nothing returning id""",
            {"p": config.id, "e": event.id[:200], "t": event.type[:120], "body": json.dumps(payload)},
        )).scalar_one_or_none()
    if fresh is None:
        return WebhookAck(status="duplicate")
    try:
        detail = await service.handle_event(uow, config, event)
        outcome = "processed" if detail is None else "ignored"
    except (AppError, SupplierError) as exc:
        outcome, detail = "failed", str(getattr(exc, "detail", None) or exc)
    async with uow.system():
        await uow.execute("update public.supplier_webhook_events set outcome = :o, detail = :d where id = :id",
                          {"o": outcome, "d": detail, "id": fresh})
    log.info("supplier_webhook", provider=provider_code, event_type=event.type, outcome=outcome, detail=detail)
    return WebhookAck(status=outcome, detail=detail)


@router.post("/v1/bookings/{booking_id}/schedule-changes/{change_id}/accept", response_model=BookingOut,
             summary="Accept the airline's new times: the supplier is told and the itinerary updated")
async def accept(booking_id: UUID, change_id: UUID, principal: CurrentPrincipal, uow: Uow) -> BookingOut:
    await service.accept_change(uow, booking_id, change_id)
    return await queries.get_booking(uow, booking_id)


class SyncOut(BaseModel):
    new_changes: int


@router.post("/v1/admin/bookings/{booking_id}/schedule-changes/sync", response_model=SyncOut,
             summary="Re-read a booking's schedule changes from its supplier")
async def sync(booking_id: UUID, principal: CurrentPrincipal, uow: Uow) -> SyncOut:
    await require_permission_anywhere(uow, "bookings.amend")
    visible = (await uow.execute("select 1 from public.bookings where id = :id", {"id": booking_id})).first()
    if visible is None:
        raise NotFound("Booking not found")
    return SyncOut(new_changes=await service.sync_booking(uow, booking_id))


class ScheduleChangeRow(BaseModel):
    id: UUID
    booking_id: UUID
    reference: str
    booking_status: str
    status: str
    route: str | None
    first_departure_was: datetime | None
    first_departure_now: datetime | None
    detected_at: datetime
    customer_notified_at: datetime | None
    resolved_at: datetime | None


@router.get("/v1/admin/schedule-changes", response_model=list[ScheduleChangeRow],
            summary="Airline schedule changes on the bookings the caller can see")
async def list_changes(principal: CurrentPrincipal, uow: Uow,
                       status: Literal["pending", "accepted", "cancelled", "changed", "all"] = "pending",
                       limit: int = Query(100, ge=1, le=500)) -> list[ScheduleChangeRow]:
    await require_permission_anywhere(uow, "bookings.read")
    rows = await uow.execute(
        """select c.id, c.booking_id, b.reference, b.status::text as booking_status, c.status,
                  (select string_agg(i.origin || '-' || i.destination, ' / ' order by i.sequence)
                     from public.booking_items i where i.booking_id = b.id) as route,
                  cast(c.removed -> 0 ->> 'departure_at' as timestamptz) as first_departure_was,
                  cast(c.added -> 0 ->> 'departure_at' as timestamptz) as first_departure_now,
                  c.detected_at, c.customer_notified_at, c.resolved_at
           from public.booking_schedule_changes c join public.bookings b on b.id = c.booking_id
           where cast(:s as text) is null or c.status = :s
           order by c.detected_at desc limit :n""", {"s": None if status == "all" else status, "n": limit})
    return [ScheduleChangeRow(**r._mapping) for r in rows]

