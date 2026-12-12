"""The public distribution API: `/api/v1/...`, authenticated with an API key (blueprint §4.6, §12).

Documented separately at /api/docs (OpenAPI at /api/v1/openapi.json); these routes are not part of the console's
own schema.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse

from app.core.idempotency import run_idempotent
from app.core.runtime import runtime
from app.modules.apidist import bookings, usage
from app.modules.apidist.auth import ApiCaller, ApiUow, any_key, check_search_quota, scoped
from app.modules.apidist.schemas import (
    ApiBooking,
    ApiBookingCreate,
    ApiBookingSummary,
    ApiCancel,
    ApiMe,
    ApiPayment,
)
from app.modules.search import service as search_service
from app.modules.search.offers import load_offer
from app.modules.search.schemas import FlightSearchRequest, FlightSearchResponse, PricedOfferOut

router = APIRouter(prefix="/api/v1")
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=255,
                                       description="A unique value per operation; retries with it are safe")]
Search = Annotated[ApiCaller, Depends(scoped("search"))]
Read = Annotated[ApiCaller, Depends(scoped("bookings.read"))]
Write = Annotated[ApiCaller, Depends(scoped("bookings.write"))]
Cancel = Annotated[ApiCaller, Depends(scoped("bookings.cancel"))]
Any = Annotated[ApiCaller, Depends(any_key)]
BookingStatus = Literal["pending_payment", "payment_failed", "payment_authorised", "supplier_booking",
                        "supplier_failed", "confirmed", "ticketed", "cancel_requested", "cancelled", "expired"]


@router.get("/me", response_model=ApiMe, tags=["account"], summary="Your client, key, limits and today's usage")
async def me(caller: Any) -> ApiMe:
    return ApiMe(client_id=caller.client_id, client_name=caller.client_name, partner_name=caller.partner_name,
                 currency=caller.currency, key_prefix=caller.key_prefix, scopes=sorted(caller.scopes),
                 plan_code=caller.plan_code, requests_per_minute=caller.requests_per_minute,
                 searches_per_day=caller.searches_per_day, usage_today=await usage.today(caller.client_id),
                 sandbox=caller.sandbox)


@router.post("/flights/search", response_model=FlightSearchResponse, tags=["flights"],
             summary="Search flights; offers are priced in your account currency and valid for 20 minutes")
async def search(body: FlightSearchRequest, request: Request, caller: Search, uow: ApiUow) -> FlightSearchResponse:
    await check_search_quota(request, caller)
    ctx = await bookings.sales_context(uow, caller)
    return await search_service.search_flights(uow, ctx, body)


@router.get("/flights/offers/{offer_id}", response_model=PricedOfferOut, tags=["flights"],
            summary="Re-check an offer with the airline and return its current price")
async def offer(offer_id: UUID, caller: Search, uow: ApiUow) -> PricedOfferOut:
    ctx = await bookings.sales_context(uow, caller)
    previous = await load_offer(runtime().redis, offer_id, ctx)
    fresh, changed = await search_service.revalidate_offer(uow, ctx, offer_id)
    return search_service.priced_offer_out(fresh, changed, previous.price.total_amount)


@router.post("/bookings", status_code=201, response_model=ApiBooking, tags=["bookings"],
             summary="Book an offer (re-checks the price; 409 price_changed if it moved)")
async def create_booking(body: ApiBookingCreate, request: Request, caller: Write, uow: ApiUow,
                         idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, ApiBooking]:
        return 201, await bookings.create(uow, caller, body)

    return await run_idempotent(uow, request, scope="POST /api/v1/bookings", payload=body, handler=handler)


@router.get("/bookings", response_model=list[ApiBookingSummary], tags=["bookings"],
            summary="Your bookings, newest first")
async def list_bookings(caller: Read, uow: ApiUow,
                        client_reference: str | None = Query(None, max_length=60),
                        status: BookingStatus | None = None,
                        before: datetime | None = Query(None, description="Keyset pagination on created_at"),
                        limit: int = Query(50, ge=1, le=200)) -> list[ApiBookingSummary]:
    return await bookings.list_bookings(uow, caller, client_reference=client_reference, status=status,
                                        before=before, limit=limit)


@router.get("/bookings/{booking_id}", response_model=ApiBooking, tags=["bookings"], summary="A booking")
async def get_booking(booking_id: UUID, caller: Read, uow: ApiUow) -> ApiBooking:
    return await bookings.get(uow, caller, booking_id)


@router.post("/bookings/{booking_id}/payments", response_model=ApiBooking, tags=["bookings"],
             summary="Pay from your wallet or credit, or with a card token; ticketing follows (webhooks report it)")
async def pay(booking_id: UUID, body: ApiPayment, request: Request, caller: Write, uow: ApiUow,
              idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, ApiBooking]:
        return 200, await bookings.pay(uow, caller, booking_id, body)

    return await run_idempotent(uow, request, scope=f"POST /api/v1/bookings/{booking_id}/payments", payload=body,
                                handler=handler)


@router.post("/bookings/{booking_id}/cancel", response_model=ApiBooking, tags=["bookings"],
             summary="Cancel: at once before payment, otherwise with the airline (refund per fare rules)")
async def cancel(booking_id: UUID, body: ApiCancel, request: Request, caller: Cancel, uow: ApiUow,
                 idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, ApiBooking]:
        return 200, await bookings.cancel(uow, caller, booking_id, body.reason)

    return await run_idempotent(uow, request, scope=f"POST /api/v1/bookings/{booking_id}/cancel", payload=body,
                                handler=handler)
