from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path, Request
from fastapi.responses import JSONResponse

from app.core.auth import CurrentPrincipal
from app.core.db import Uow
from app.core.idempotency import run_idempotent
from app.core.runtime import runtime
from app.modules.bookings.schemas import BookingOut
from app.modules.marketing.attribution import ATTRIBUTION_HEADER, attribute_booking
from app.modules.products import service
from app.modules.products.offers import load_offer
from app.modules.products.schemas import (
    ProductBookingCreate,
    ProductName,
    ProductPricedOfferOut,
    ProductSearchRequest,
    ProductSearchResponse,
)
from app.modules.sales.context import resolve_sales_context
from app.modules.search.service import shows_source

router = APIRouter(prefix="/v1/products", tags=["products"])
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=255)]


@router.post("/{product}/search", response_model=ProductSearchResponse,
             summary="Search hotels, car rentals or cruises across the suppliers enabled for the caller's channel")
async def search(product: Annotated[ProductName, Path()], body: ProductSearchRequest, request: Request,
                 uow: Uow) -> ProductSearchResponse:
    ctx = await resolve_sales_context(uow, request, product)
    return await service.search(uow, ctx, product, body)


@router.get("/{product}/offers/{offer_id}", response_model=ProductPricedOfferOut,
            summary="Re-validate a hotel, car or cruise offer with the supplier and return its current price")
async def get_offer(product: Annotated[ProductName, Path()], offer_id: UUID, request: Request,
                    uow: Uow) -> ProductPricedOfferOut:
    ctx = await resolve_sales_context(uow, request, product)
    previous = await load_offer(runtime().redis, offer_id, ctx, product)
    offer, changed = await service.revalidate(uow, ctx, product, offer_id)
    return service.priced_out(offer, changed, previous, shows_source(uow, ctx))


@router.post("/{product}/bookings", status_code=201, response_model=BookingOut,
             summary="Book a hotel, car or cruise offer (re-validates price; idempotent). Pay with "
                     "POST /v1/bookings/{id}/payments")
async def create_booking(product: Annotated[ProductName, Path()], body: ProductBookingCreate, request: Request,
                         principal: CurrentPrincipal, uow: Uow, idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, BookingOut]:
        ctx = await resolve_sales_context(uow, request, product)
        booking = await service.create_booking(uow, ctx, product, body)
        await attribute_booking(uow, ctx, booking.id, request.headers.get(ATTRIBUTION_HEADER))
        return 201, booking

    return await run_idempotent(uow, request, scope=f"POST /v1/products/{product}/bookings", payload=body,
                                handler=handler)
