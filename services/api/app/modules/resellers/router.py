"""Reseller network API (blueprint P5): downstream partners, terms, restricted bookings and statements."""

from datetime import UTC, date, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query

from app.core.auth import CurrentPrincipal
from app.core.csvout import Format, csv_response
from app.core.db import Uow
from app.core.errors import Unprocessable
from app.modules.resellers import service
from app.modules.resellers.schemas import (
    DownstreamBooking,
    DownstreamCreate,
    DownstreamUpdate,
    NetworkOut,
    ResellerTermsIn,
    ResellerTermsOut,
    StatementOut,
)

router = APIRouter(prefix="/v1/reseller", tags=["reseller"])
BookingStatus = Literal["pending_payment", "payment_failed", "payment_authorised", "supplier_booking",
                        "supplier_failed", "confirmed", "ticketed", "cancel_requested", "cancelled", "expired"]


@router.get("/network", response_model=NetworkOut, summary="Partners above and below mine, with current terms")
async def network(principal: CurrentPrincipal, uow: Uow) -> NetworkOut:
    return await service.network(uow)


@router.post("/downstream", status_code=201, response_model=NetworkOut,
             summary="Refer a new partner to sell below mine (staff verify and activate it)")
async def refer(body: DownstreamCreate, principal: CurrentPrincipal, uow: Uow) -> NetworkOut:
    return await service.refer(uow, body)


@router.patch("/downstream/{partner_id}", response_model=NetworkOut,
              summary="My account reference for a partner directly below mine")
async def update_downstream(partner_id: UUID, body: DownstreamUpdate, principal: CurrentPrincipal,
                            uow: Uow) -> NetworkOut:
    return await service.update_downstream(uow, partner_id, body)


@router.put("/downstream/{partner_id}/terms", response_model=NetworkOut,
            summary="New terms for a partner directly below mine (applies to new searches)")
async def set_terms(partner_id: UUID, body: ResellerTermsIn, principal: CurrentPrincipal, uow: Uow) -> NetworkOut:
    return await service.set_terms(uow, partner_id, body)


@router.get("/downstream/{partner_id}/terms", response_model=list[ResellerTermsOut],
            summary="Terms history for a partner directly below mine")
async def terms_history(partner_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[ResellerTermsOut]:
    return await service.terms_history(uow, partner_id)


@router.get("/bookings", response_model=list[DownstreamBooking],
            summary="Sales by partners below mine (no traveller, customer or seller margin)")
async def bookings(principal: CurrentPrincipal, uow: Uow, partner_id: UUID | None = None,
                   status: BookingStatus | None = None, date_from: date | None = Query(None, alias="from"),
                   date_to: date | None = Query(None, alias="to"), reference: str | None = Query(None, max_length=60),
                   limit: int = Query(100, ge=1, le=5000), offset: int = Query(0, ge=0), format: Format = "json"):
    rows = await service.bookings(uow, partner_id=partner_id, status=status, date_from=date_from, date_to=date_to,
                                  reference=reference, limit=limit if format == "csv" else min(limit, 500),
                                  offset=offset)
    return csv_response(rows, "downstream-bookings.csv", DownstreamBooking) if format == "csv" else rows


@router.get("/statement", response_model=StatementOut,
            summary="Markup earned on downstream sales ticketed in a period, by selling partner")
async def statement(principal: CurrentPrincipal, uow: Uow, date_from: date | None = Query(None, alias="from"),
                    date_to: date | None = Query(None, alias="to")) -> StatementOut:
    date_to = date_to or datetime.now(UTC).date()
    date_from = date_from or date_to.replace(day=1)
    if date_from > date_to or date_to - date_from > timedelta(days=366):
        raise Unprocessable("Choose a range of up to one year", extra={"code": "bad_range"})
    return await service.statement(uow, date_from, date_to)
