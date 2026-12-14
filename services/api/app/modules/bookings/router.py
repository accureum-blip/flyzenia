from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse, Response

from app.core import ratelimit
from app.core.auth import CurrentPrincipal
from app.core.context import get_request_info
from app.core.db import Uow
from app.core.idempotency import run_idempotent
from app.core.permissions import require_permission_anywhere
from app.modules.bookings import documents, queries, service
from app.modules.bookings.schemas import (
    BalancePayment,
    BookingCreate,
    BookingFind,
    BookingOut,
    BookingSummary,
    CancelRequest,
    PaymentCreate,
)
from app.modules.marketing.attribution import ATTRIBUTION_HEADER, attribute_booking
from app.modules.sales.context import resolve_sales_context

router = APIRouter(prefix="/v1/bookings", tags=["bookings"])
admin_router = APIRouter(prefix="/v1/admin/bookings", tags=["admin"])
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=255)]
BookingStatus = Literal["pending_approval", "approval_rejected",
                        "pending_payment", "payment_failed", "payment_authorised", "supplier_booking",
                        "supplier_failed", "confirmed", "ticketed", "cancel_requested", "cancelled", "expired"]


@router.post("", status_code=201, response_model=BookingOut,
             summary="Create a booking from an offer (re-validates price; idempotent)")
async def create_booking(body: BookingCreate, request: Request, principal: CurrentPrincipal, uow: Uow,
                         idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, BookingOut]:
        ctx = await resolve_sales_context(uow, request)
        booking = await service.create_booking(uow, ctx, body)
        # Storefronts forward the shopper's marketing click (fz_attr cookie): last-click attribution (Phase 10).
        await attribute_booking(uow, ctx, booking.id, request.headers.get(ATTRIBUTION_HEADER))
        return 201, booking

    return await run_idempotent(uow, request, scope="POST /v1/bookings", payload=body, handler=handler)


@router.get("", response_model=list[BookingSummary], summary="The caller's own bookings")
async def my_bookings(principal: CurrentPrincipal, uow: Uow,
                      limit: int = Query(50, ge=1, le=200)) -> list[BookingSummary]:
    return await queries.list_my_bookings(uow, limit)


@router.post("/find", response_model=BookingOut,
             summary="Find a booking by its reference and contact email (guests; rate limited, read-only)")
async def find_booking(body: BookingFind, request: Request, uow: Uow) -> BookingOut:
    await ratelimit.enforce("booking-find", get_request_info().ip_address or "unknown", limit=10, window_seconds=900)
    ctx = await resolve_sales_context(uow, request)
    return await queries.find_booking(uow, ctx.tenant_id, body.reference, body.email)


@router.get("/{booking_id}", response_model=BookingOut, summary="Booking detail (visibility enforced by RLS)")
async def get_booking(booking_id: UUID, principal: CurrentPrincipal, uow: Uow) -> BookingOut:
    return await queries.get_booking(uow, booking_id)


@router.get("/{booking_id}/documents/{kind}", response_class=Response,
            summary="E-ticket and itinerary, or receipt, as a PDF in the selling brand's name",
            responses={200: {"content": {"application/pdf": {}}}})
async def booking_document(booking_id: UUID, kind: documents.Kind, principal: CurrentPrincipal,
                           uow: Uow) -> Response:
    filename, pdf = await documents.render(uow, booking_id, kind)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/{booking_id}/payments", response_model=BookingOut,
             summary="Authorise payment; on success the booking is sent to the supplier (idempotent)")
async def pay(booking_id: UUID, body: PaymentCreate, request: Request, principal: CurrentPrincipal, uow: Uow,
              idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, BookingOut]:
        return 200, await service.pay_booking(uow, booking_id, body)

    return await run_idempotent(uow, request, scope=f"POST /v1/bookings/{booking_id}/payments",
                                payload=body, handler=handler)


@router.post("/{booking_id}/balance-payment", response_model=BookingOut,
             summary="Cruises booked on a deposit: pay the balance by card; vouchers follow (idempotent)")
async def pay_balance(booking_id: UUID, body: BalancePayment, request: Request, principal: CurrentPrincipal,
                      uow: Uow, idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, BookingOut]:
        return 200, await service.pay_balance(uow, booking_id, body)

    return await run_idempotent(uow, request, scope=f"POST /v1/bookings/{booking_id}/balance-payment",
                                payload=body, handler=handler)


@router.post("/{booking_id}/cancel", response_model=BookingOut, summary="Request cancellation (idempotent)")
async def cancel(booking_id: UUID, body: CancelRequest, request: Request, principal: CurrentPrincipal, uow: Uow,
                 idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, BookingOut]:
        return 200, await service.request_cancellation(uow, booking_id, body)

    return await run_idempotent(uow, request, scope=f"POST /v1/bookings/{booking_id}/cancel",
                                payload=body, handler=handler)


@admin_router.get("", response_model=list[BookingSummary], summary="All bookings visible to the caller")
async def list_bookings(
    principal: CurrentPrincipal, uow: Uow,
    status: BookingStatus | None = None,
    reference: str | None = Query(None, max_length=12),
    channel: Literal["b2c", "b2b", "white_label", "api"] | None = None,
    balance: Literal["due", "overdue"] | None = Query(
        None, description="Cruises booked on a deposit whose balance is unpaid (due) or past its due date (overdue)"),
    before: datetime | None = Query(None, description="Keyset pagination on created_at"),
    limit: int = Query(50, ge=1, le=200),
) -> list[BookingSummary]:
    await require_permission_anywhere(uow, "bookings.read")
    return await queries.list_bookings(uow, status=status, reference=reference, channel=channel,
                                       before=before, limit=limit, balance=balance)
