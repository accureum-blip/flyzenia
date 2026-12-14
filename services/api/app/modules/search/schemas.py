from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

IATA = Field(pattern=r"^[A-Z]{3}$", description="IATA airport/city code")


class FlightSearchRequest(BaseModel):
    origin: str = IATA
    destination: str = IATA
    departure_date: date
    return_date: date | None = None
    adults: int = Field(1, ge=1, le=9)
    children: int = Field(0, ge=0, le=8)
    infants: int = Field(0, ge=0, le=9)
    cabin: Literal["economy", "premium_economy", "business", "first"] = "economy"

    @field_validator("origin", "destination", mode="before")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.strip().upper() if isinstance(v, str) else v

    @model_validator(mode="after")
    def _check(self) -> "FlightSearchRequest":
        today = datetime.now(UTC).date()
        if self.origin == self.destination:
            raise ValueError("origin and destination must differ")
        if self.departure_date < today:
            raise ValueError("departure_date is in the past")
        if self.return_date is not None and self.return_date < self.departure_date:
            raise ValueError("return_date is before departure_date")
        if self.infants > self.adults:
            raise ValueError("each infant must travel with an adult")
        if self.adults + self.children + self.infants > 9:
            raise ValueError("at most 9 passengers per booking")
        return self


class SegmentOut(BaseModel):
    carrier: str
    carrier_name: str
    flight_number: str
    origin: str
    destination: str
    departure_at: datetime
    arrival_at: datetime
    cabin: str
    aircraft: str | None


class JourneyOut(BaseModel):
    origin: str
    destination: str
    departure_at: datetime
    arrival_at: datetime
    duration_minutes: int
    stops: int
    segments: list[SegmentOut]


Rule = Literal["free", "fee", "not_allowed", "unknown"]


class FareTermsOut(BaseModel):
    """The fare rules shoppers see before booking. Fees are in the offer's selling currency for the whole booking
    (all passengers), before departure; "unknown" when the supplier does not say."""
    brand: str
    refundable: bool
    checked_bags: int
    cabin_bags: int
    changes: Rule = "unknown"
    change_fee: Decimal | None = None
    cancellation: Rule = "unknown"
    cancellation_fee: Decimal | None = None


class PartnerPriceOut(BaseModel):
    """For partner users only: what the partner pays and earns. Platform cost and markup stay hidden."""

    net_amount: Decimal = Field(description="Charged to the partner's wallet or credit")
    agency_markup_amount: Decimal = Field(description="The partner's own markup, included in total_amount")
    commission_amount: Decimal = Field(description="Paid to the partner when the booking is ticketed")


class PriceOut(BaseModel):
    """Customer-facing price. Supplier cost and markup are never exposed."""

    currency: str
    fare_amount: Decimal
    fees_amount: Decimal
    total_amount: Decimal
    partner: PartnerPriceOut | None = None


class OfferSourceOut(BaseModel):
    """Which API connection supplied the offer. Shown to platform staff and B2B agents only."""

    code: str
    name: str


class ProviderResultOut(BaseModel):
    code: str
    name: str
    offers: int = Field(description="Offers returned by this connection, before de-duplication")
    shown: int = Field(description="Offers from this connection in the result list")
    error: str | None = None


class OfferOut(BaseModel):
    id: UUID
    journeys: list[JourneyOut]
    fare: FareTermsOut
    passengers: dict[str, int]
    validating_carrier: str
    price: PriceOut
    expires_at: datetime
    source: OfferSourceOut | None = None


class FlightSearchResponse(BaseModel):
    search_id: UUID
    currency: str
    offers: list[OfferOut]
    providers_queried: int
    providers_failed: int
    providers: list[ProviderResultOut] | None = Field(
        None, description="Per-connection results (platform staff and B2B agents only)")


class PricedOfferOut(OfferOut):
    price_changed: bool
    previous_total: Decimal | None


class ExtraServiceOut(BaseModel):
    id: str = Field(description="Pass this id in the booking's `extras` to buy it")
    kind: Literal["bag", "seat"]
    passenger_type: Literal["adult", "child", "infant"]
    passenger_number: int = Field(description="Position among passengers of this type, from 1, in booking order")
    journey_index: int | None = Field(description="0 = outbound, 1 = return; null for a bag covering every journey")
    segment_index: int | None = Field(description="Flight within the journey, from 0 (seats)")
    seat: str | None
    description: str
    max_quantity: int
    amount: Decimal = Field(description="Price per unit in the offer's selling currency")


class SeatMapOut(BaseModel):
    journey_index: int
    segment_index: int
    flight: str = Field(description="e.g. 'ZX123 LHR-JFK'")
    rows: list[list[str | None]] = Field(description="Seat designators left to right; null is an aisle or no seat")


class OfferExtrasOut(BaseModel):
    offer_id: UUID
    currency: str
    available: bool = Field(description="False when the supplier does not sell extras or could not be reached")
    message: str | None = None
    services: list[ExtraServiceOut]
    seat_maps: list[SeatMapOut]
