"""Short-lived offer cache (Redis). An offer is bound to the sales context it was priced for."""

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import TypeAdapter
from redis.asyncio import Redis

from app.core.errors import NotFound
from app.core.money import round_money
from app.modules.pricing.engine import PriceBreakdown
from app.modules.sales.context import SalesContext
from app.modules.search.schemas import (
    FareTermsOut,
    JourneyOut,
    OfferOut,
    OfferSourceOut,
    PartnerPriceOut,
    PriceOut,
    Rule,
    SegmentOut,
)
from app.suppliers.base import SupplierOffer

_offer_adapter = TypeAdapter(SupplierOffer)


@dataclass
class CachedOffer:
    id: UUID
    provider_id: UUID
    supplier: SupplierOffer
    price: PriceBreakdown
    tenant_id: UUID
    channel: str
    user_id: UUID | None
    partner_id: UUID | None = None
    criteria: dict[str, Any] | None = None   # the search that produced it (quotes search again with it)
    provider_name: str | None = None

    def to_json(self) -> str:
        return json.dumps({
            "id": str(self.id), "provider_id": str(self.provider_id),
            "supplier": _offer_adapter.dump_python(self.supplier, mode="json"),
            "price": self.price.to_json(), "tenant_id": str(self.tenant_id), "channel": self.channel,
            "user_id": str(self.user_id) if self.user_id else None,
            "partner_id": str(self.partner_id) if self.partner_id else None,
            "criteria": self.criteria, "provider_name": self.provider_name,
        })

    @classmethod
    def from_json(cls, raw: str) -> "CachedOffer":
        d: dict[str, Any] = json.loads(raw)
        return cls(
            id=UUID(d["id"]), provider_id=UUID(d["provider_id"]),
            supplier=_offer_adapter.validate_python(d["supplier"]), price=PriceBreakdown.from_json(d["price"]),
            tenant_id=UUID(d["tenant_id"]), channel=d["channel"],
            user_id=UUID(d["user_id"]) if d["user_id"] else None,
            partner_id=UUID(d["partner_id"]) if d.get("partner_id") else None,
            criteria=d.get("criteria"), provider_name=d.get("provider_name"),
        )

    def to_public(self, show_source: bool = False) -> OfferOut:
        return OfferOut(
            id=self.id,
            journeys=[
                JourneyOut(origin=j.origin, destination=j.destination, departure_at=j.departure_at,
                           arrival_at=j.arrival_at, duration_minutes=j.duration_minutes, stops=len(j.segments) - 1,
                           segments=[SegmentOut(**s.__dict__) for s in j.segments])
                for j in self.supplier.journeys
            ],
            fare=self._fare_terms(),
            passengers={str(k): v for k, v in self.supplier.passengers.items()},
            validating_carrier=self.supplier.validating_carrier,
            price=PriceOut(currency=self.price.currency,
                           fare_amount=self.price.total_amount - self.price.fees_amount,
                           fees_amount=self.price.fees_amount, total_amount=self.price.total_amount,
                           partner=PartnerPriceOut(net_amount=self.price.net_amount,
                                                   agency_markup_amount=self.price.agency_markup_amount,
                                                   commission_amount=self.price.commission_amount)
                           if self.partner_id else None),
            expires_at=self.supplier.expires_at,
            source=OfferSourceOut(code=self.supplier.provider_code,
                                  name=self.provider_name or self.supplier.provider_code) if show_source else None,
        )


    def _fare_terms(self) -> FareTermsOut:
        f = self.supplier.fare
        out = FareTermsOut(brand=f.brand, refundable=f.refundable, checked_bags=f.checked_bags, cabin_bags=f.cabin_bags)
        if not f.conditions_known:
            return out
        changes, change_fee = self._rule(f.change_penalty)
        cancellation, cancellation_fee = self._rule(f.cancel_penalty)
        return out.model_copy(update={"changes": changes, "change_fee": change_fee,
                                      "cancellation": cancellation, "cancellation_fee": cancellation_fee})

    def _rule(self, penalty: Decimal | None) -> tuple[Rule, Decimal | None]:
        """A supplier penalty in the shopper's currency, at the rate the offer was priced with."""
        if penalty is None:
            return "not_allowed", None
        fee = round_money(penalty * self.price.fx_rate, self.price.currency)
        return ("free", None) if fee == 0 else ("fee", fee)


def _key(offer_id: UUID) -> str:
    return f"offer:{offer_id}"


def new_offer_id() -> UUID:
    return uuid4()


async def save_offer(redis: Redis, offer: CachedOffer, ttl_seconds: int) -> None:
    await redis.set(_key(offer.id), offer.to_json(), ex=ttl_seconds)


async def load_offer(redis: Redis, offer_id: UUID, ctx: SalesContext) -> CachedOffer:
    raw = await redis.get(_key(offer_id))
    if raw is None:
        raise NotFound("Offer has expired; please search again")
    offer = CachedOffer.from_json(str(raw))
    # Offers priced for one tenant/channel/partner can never be used from another.
    if offer.tenant_id != ctx.tenant_id or offer.channel != ctx.channel or offer.partner_id != ctx.partner_id:
        raise NotFound("Offer has expired; please search again")
    return offer
