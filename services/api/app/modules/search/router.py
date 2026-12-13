from uuid import UUID

from fastapi import APIRouter, Request

from app.core.db import Uow
from app.core.runtime import runtime
from app.modules.sales.context import resolve_sales_context
from app.modules.search import extras, service
from app.modules.search.offers import load_offer
from app.modules.search.schemas import FlightSearchRequest, FlightSearchResponse, OfferExtrasOut, PricedOfferOut

router = APIRouter(prefix="/v1/flights", tags=["flights"])


@router.post("/search", response_model=FlightSearchResponse,
             summary="Search flights across the providers enabled for the caller's channel")
async def search(body: FlightSearchRequest, request: Request, uow: Uow) -> FlightSearchResponse:
    ctx = await resolve_sales_context(uow, request)
    return await service.search_flights(uow, ctx, body)


@router.get("/offers/{offer_id}", response_model=PricedOfferOut,
            summary="Re-validate an offer with the supplier and return its current price")
async def get_offer(offer_id: UUID, request: Request, uow: Uow) -> PricedOfferOut:
    ctx = await resolve_sales_context(uow, request)
    previous = await load_offer(runtime().redis, offer_id, ctx)
    offer, changed = await service.revalidate_offer(uow, ctx, offer_id)
    return service.priced_offer_out(offer, changed, previous.price.total_amount, service.shows_source(uow, ctx))


@router.get("/offers/{offer_id}/extras", response_model=OfferExtrasOut,
            summary="Seats and bags that can be bought with this offer, priced in its selling currency")
async def get_offer_extras(offer_id: UUID, request: Request, uow: Uow) -> OfferExtrasOut:
    ctx = await resolve_sales_context(uow, request)
    return await extras.offer_extras(uow, ctx, offer_id)
