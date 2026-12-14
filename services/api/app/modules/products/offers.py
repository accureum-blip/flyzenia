"""Short-lived cache of priced hotel, car and cruise offers (Redis), bound to the sales context."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, time
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter
from redis.asyncio import Redis

from app.core.errors import NotFound
from app.core.money import round_money
from app.modules.pricing.engine import PriceBreakdown
from app.modules.products.schemas import DepositOut, ProductOfferOut
from app.modules.sales.context import SalesContext
from app.modules.search.schemas import OfferSourceOut, PartnerPriceOut, PriceOut
from app.suppliers.products import ProductOffer

_adapter = TypeAdapter(ProductOffer)


@dataclass
class CachedProductOffer:
    id: UUID
    provider_id: UUID
    supplier: ProductOffer
    price: PriceBreakdown
    tenant_id: UUID
    channel: str
    user_id: UUID | None
    partner_id: UUID | None = None
    provider_name: str | None = None

    def to_json(self) -> str:
        return json.dumps({
            "id": str(self.id), "provider_id": str(self.provider_id),
            "supplier": _adapter.dump_python(self.supplier, mode="json"), "price": self.price.to_json(),
            "tenant_id": str(self.tenant_id), "channel": self.channel,
            "user_id": str(self.user_id) if self.user_id else None,
            "partner_id": str(self.partner_id) if self.partner_id else None, "provider_name": self.provider_name,
        })

    @classmethod
    def from_json(cls, raw: str) -> "CachedProductOffer":
        d: dict[str, Any] = json.loads(raw)
        return cls(
            id=UUID(d["id"]), provider_id=UUID(d["provider_id"]), supplier=_adapter.validate_python(d["supplier"]),
            price=PriceBreakdown.from_json(d["price"]), tenant_id=UUID(d["tenant_id"]), channel=d["channel"],
            user_id=UUID(d["user_id"]) if d["user_id"] else None,
            partner_id=UUID(d["partner_id"]) if d.get("partner_id") else None, provider_name=d.get("provider_name"),
        )

    def deposit(self) -> tuple[Decimal, datetime] | None:
        """Cruises: what the customer pays now and when the rest is due. The supplier's deposit share of its
        price is applied to our selling price, so markup and fees are split the same way."""
        s, p = self.supplier, self.price
        if s.deposit_amount is None or s.balance_due is None or not 0 < s.deposit_amount < s.total_amount:
            return None
        amount = round_money(p.total_amount * s.deposit_amount / s.total_amount, p.currency)
        if not 0 < amount < p.total_amount:
            return None
        return amount, datetime.combine(s.balance_due, time(12), UTC)

    def to_public(self, show_source: bool = False) -> ProductOfferOut:
        s, p = self.supplier, self.price
        dep = self.deposit()
        return ProductOfferOut(
            id=self.id, product=s.product, name=s.name, category=s.category, location=s.location,
            location_name=s.location_name, end_location=s.end_location, start_at=s.start_at, end_at=s.end_at,
            guests=dict(s.guests),
            refundable=s.refundable, cancellation_policy=s.cancellation_policy, features=list(s.features),
            facts=dict(s.details),
            price=PriceOut(currency=p.currency, fare_amount=p.total_amount - p.fees_amount, fees_amount=p.fees_amount,
                           total_amount=p.total_amount,
                           partner=PartnerPriceOut(net_amount=p.net_amount, agency_markup_amount=p.agency_markup_amount,
                                                   commission_amount=p.commission_amount)
                           if self.partner_id else None),
            expires_at=s.expires_at,
            deposit=DepositOut(amount=dep[0], balance_amount=p.total_amount - dep[0], balance_due_at=dep[1])
            if dep else None,
            source=OfferSourceOut(code=s.provider_code, name=self.provider_name or s.provider_code)
            if show_source else None,
        )


def _key(offer_id: UUID) -> str:
    return f"poffer:{offer_id}"


async def save_offer(redis: Redis, offer: CachedProductOffer, ttl_seconds: int) -> None:
    await redis.set(_key(offer.id), offer.to_json(), ex=ttl_seconds)


async def load_offer(redis: Redis, offer_id: UUID, ctx: SalesContext, product: str) -> CachedProductOffer:
    raw = await redis.get(_key(offer_id))
    if raw is None:
        raise NotFound("Offer has expired; please search again")
    offer = CachedProductOffer.from_json(str(raw))
    if (offer.tenant_id != ctx.tenant_id or offer.channel != ctx.channel or offer.partner_id != ctx.partner_id
            or offer.supplier.product != product):
        raise NotFound("Offer has expired; please search again")
    return offer
