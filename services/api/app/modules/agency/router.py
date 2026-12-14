"""Agent desk API for partner users: customers, quotes, bookings, dashboard (blueprint §4.2, §8.2)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse

from app.core.auth import CurrentPrincipal
from app.core.csvout import Format, csv_response
from app.core.db import Uow
from app.core.idempotency import run_idempotent
from app.modules.agency import bookings, customers, listing, quotes
from app.modules.agency.access import load_agent
from app.modules.agency.schemas import (
    CustomerDetail,
    CustomerIn,
    CustomerOut,
    CustomerUpdate,
    DashboardOut,
    ItinerarySend,
    PartnerBookingCreate,
    PartnerBookingSummary,
    QuoteCreate,
    QuoteOut,
    QuoteReprice,
    QuoteSend,
    QuoteSummary,
    TravellerIn,
)
from app.modules.bookings.router import BookingStatus
from app.modules.bookings.schemas import BookingOut

router = APIRouter(prefix="/v1/partner", tags=["agent-desk"])
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=255)]


@router.get("/dashboard", response_model=DashboardOut, summary="Sales overview for what the caller may see")
async def get_dashboard(principal: CurrentPrincipal, uow: Uow) -> DashboardOut:
    return await bookings.dashboard(uow)


# -------------------------------------------------------------- customers --
@router.get("/customers", response_model=list[CustomerOut], summary="The partner's customers")
async def list_customers(principal: CurrentPrincipal, uow: Uow, q: str | None = Query(None, max_length=100),
                         limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)) -> list[CustomerOut]:
    return await customers.list_customers(uow, q=q, limit=limit, offset=offset)


@router.post("/customers", status_code=201, response_model=CustomerDetail, summary="Create a customer profile")
async def create_customer(body: CustomerIn, request: Request, principal: CurrentPrincipal, uow: Uow,
                          idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, CustomerDetail]:
        return 201, await customers.create_customer(uow, body)

    return await run_idempotent(uow, request, scope="POST /v1/partner/customers", payload=body, handler=handler)


@router.get("/customers/{customer_id}", response_model=CustomerDetail,
            summary="Customer profile with travellers, bookings and quotes")
async def get_customer(customer_id: UUID, principal: CurrentPrincipal, uow: Uow) -> CustomerDetail:
    return await customers.customer_detail(uow, customer_id)


@router.patch("/customers/{customer_id}", response_model=CustomerDetail, summary="Edit or close a customer")
async def update_customer(customer_id: UUID, body: CustomerUpdate, principal: CurrentPrincipal,
                          uow: Uow) -> CustomerDetail:
    return await customers.update_customer(uow, customer_id, body)


@router.post("/customers/{customer_id}/travellers", status_code=201, response_model=CustomerDetail,
             summary="Save a traveller on the customer's profile")
async def add_traveller(customer_id: UUID, body: TravellerIn, principal: CurrentPrincipal,
                        uow: Uow) -> CustomerDetail:
    return await customers.add_traveller(uow, customer_id, body)


@router.put("/customers/{customer_id}/travellers/{traveller_id}", response_model=CustomerDetail,
            summary="Replace a saved traveller (omit document_number to keep the stored one)")
async def update_traveller(customer_id: UUID, traveller_id: UUID, body: TravellerIn, principal: CurrentPrincipal,
                           uow: Uow) -> CustomerDetail:
    return await customers.update_traveller(uow, customer_id, traveller_id, body)


@router.delete("/customers/{customer_id}/travellers/{traveller_id}", response_model=CustomerDetail,
               summary="Remove a saved traveller")
async def delete_traveller(customer_id: UUID, traveller_id: UUID, principal: CurrentPrincipal,
                           uow: Uow) -> CustomerDetail:
    return await customers.delete_traveller(uow, customer_id, traveller_id)


# ----------------------------------------------------------------- quotes --
@router.get("/quotes", response_model=list[QuoteSummary], summary="Quotes the caller may see")
async def list_quotes(principal: CurrentPrincipal, uow: Uow,
                      status: Literal["open", "sent", "booked", "cancelled", "expired"] | None = None,
                      mine: bool = False, customer_id: UUID | None = None,
                      limit: int = Query(50, ge=1, le=200)) -> list[QuoteSummary]:
    agent = await load_agent(uow)
    return await listing.partner_quotes(uow, agent, status=status, mine=mine, customer_id=customer_id, limit=limit)


@router.post("/quotes", status_code=201, response_model=QuoteOut, summary="Quote an offer to a customer")
async def create_quote(body: QuoteCreate, request: Request, principal: CurrentPrincipal, uow: Uow,
                       idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, QuoteOut]:
        return 201, await quotes.create_quote(uow, request, body)

    return await run_idempotent(uow, request, scope="POST /v1/partner/quotes", payload=body, handler=handler)


@router.get("/quotes/{quote_id}", response_model=QuoteOut, summary="Quote detail")
async def get_quote(quote_id: UUID, principal: CurrentPrincipal, uow: Uow) -> QuoteOut:
    return await quotes.get_quote(uow, quote_id, agent=await load_agent(uow))


@router.post("/quotes/{quote_id}/send", response_model=QuoteOut, summary="Email the quote to the customer")
async def send_quote(quote_id: UUID, body: QuoteSend, principal: CurrentPrincipal, uow: Uow) -> QuoteOut:
    return await quotes.send_quote(uow, quote_id, body)


@router.post("/quotes/{quote_id}/reprice", response_model=QuoteOut,
             summary="Check the quote's price with the airline again (emails the customer if it changed)")
async def reprice_quote(quote_id: UUID, request: Request, principal: CurrentPrincipal, uow: Uow,
                        body: QuoteReprice | None = None) -> QuoteOut:
    return await quotes.reprice_quote(uow, request, quote_id, body or QuoteReprice())


@router.post("/quotes/{quote_id}/cancel", response_model=QuoteOut, summary="Withdraw a quote")
async def cancel_quote(quote_id: UUID, principal: CurrentPrincipal, uow: Uow) -> QuoteOut:
    return await quotes.cancel_quote(uow, quote_id)


# --------------------------------------------------------------- bookings --
@router.get("/bookings", response_model=list[PartnerBookingSummary],
            summary="Partner bookings the caller may see (own, team, branch or all, by role)")
async def list_bookings(principal: CurrentPrincipal, uow: Uow, status: BookingStatus | None = None,
                        reference: str | None = Query(None, max_length=12), mine: bool = False,
                        customer_id: UUID | None = None, before: datetime | None = None,
                        limit: int = Query(50, ge=1, le=1000), format: Format = "json"):
    agent = await load_agent(uow)
    rows = await listing.partner_bookings(uow, agent, status=status, reference=reference, mine=mine,
                                          customer_id=customer_id, before=before, limit=limit)
    return csv_response(rows, "bookings.csv", PartnerBookingSummary) if format == "csv" else rows


@router.post("/bookings", status_code=201, response_model=BookingOut,
             summary="Book an offer or a quote for a customer (re-validates price; idempotent)")
async def create_booking(body: PartnerBookingCreate, request: Request, principal: CurrentPrincipal, uow: Uow,
                         idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, BookingOut]:
        return 201, await bookings.create_partner_booking(uow, request, body)

    return await run_idempotent(uow, request, scope="POST /v1/partner/bookings", payload=body, handler=handler)


@router.post("/bookings/{booking_id}/send-itinerary", response_model=BookingOut,
             summary="Email the itinerary to the customer (or another address)")
async def send_itinerary(booking_id: UUID, body: ItinerarySend, principal: CurrentPrincipal, uow: Uow) -> BookingOut:
    return await bookings.send_itinerary(uow, booking_id, body)
