"""Promo codes and offers: the website's checkout and offers section, and their management in the console."""

from uuid import UUID

from fastapi import APIRouter, Request

from app.core.auth import CurrentPrincipal, OptionalPrincipal
from app.core.db import Uow
from app.core.permissions import require_permission
from app.core.runtime import runtime
from app.modules.products.offers import load_offer as load_product_offer
from app.modules.promotions import service
from app.modules.promotions.schemas import (
    PromoQuote,
    PromoQuoteIn,
    PromotionIn,
    PromotionOut,
    PromotionUpdate,
    PublicOffer,
    RedemptionOut,
)
from app.modules.sales.context import resolve_sales_context
from app.modules.search.offers import load_offer

router = APIRouter(prefix="/v1/promotions", tags=["promotions"])
admin_router = APIRouter(prefix="/v1/admin/promotions", tags=["promotions"])


@router.post("/quote", response_model=PromoQuote,
             summary="The discount a promo code (or, without one, the best automatic offer) gives on an offer. "
                     "Only on the platform's own website; agents and agency websites get no promotions")
async def quote(body: PromoQuoteIn, request: Request, principal: OptionalPrincipal, uow: Uow) -> PromoQuote:
    ctx = await resolve_sales_context(uow, request, body.product)
    if body.product == "flight":
        trip = service.flight_trip(await load_offer(runtime().redis, body.offer_id, ctx))
    else:
        trip = service.product_trip(await load_product_offer(runtime().redis, body.offer_id, ctx, body.product))
    applied = await service.apply(uow, ctx, trip, body.code, user_id=principal.user_id if principal else None,
                                  email=principal.email if principal else None)
    if applied is None:
        return PromoQuote(applied=False, currency=trip.currency, total_before=trip.total, total_after=trip.total)
    return PromoQuote(applied=True, automatic=applied.code is None, code=applied.code, name=applied.name,
                      description=applied.description, currency=trip.currency, discount_amount=applied.amount,
                      total_before=trip.total, total_after=trip.total - applied.amount)


@router.get("/offers", response_model=list[PublicOffer], summary="Featured offers for the website's home page")
async def offers(request: Request, uow: Uow) -> list[PublicOffer]:
    ctx = await resolve_sales_context(uow, request)
    return await service.featured(uow, ctx)


@admin_router.get("", response_model=list[PromotionOut], summary="Promo codes and offers of the platform's website")
async def list_promotions(principal: CurrentPrincipal, uow: Uow) -> list[PromotionOut]:
    await require_permission(uow, "pricing.read")
    return await service.list_promotions(uow)


@admin_router.post("", status_code=201, response_model=PromotionOut, summary="Create a promo code or offer")
async def create_promotion(body: PromotionIn, principal: CurrentPrincipal, uow: Uow) -> PromotionOut:
    await require_permission(uow, "pricing.manage")
    return await service.create(uow, body)


@admin_router.patch("/{promotion_id}", response_model=PromotionOut,
                    summary="Rename, pause or resume, feature, end or cap a promotion")
async def update_promotion(promotion_id: UUID, body: PromotionUpdate, principal: CurrentPrincipal,
                           uow: Uow) -> PromotionOut:
    await require_permission(uow, "pricing.manage")
    return await service.update(uow, promotion_id, body)


@admin_router.get("/{promotion_id}/redemptions", response_model=list[RedemptionOut],
                  summary="Bookings that used a promotion")
async def list_redemptions(promotion_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[RedemptionOut]:
    await require_permission(uow, "pricing.read")
    await service.get(uow, promotion_id)
    return await service.redemptions(uow, promotion_id)
