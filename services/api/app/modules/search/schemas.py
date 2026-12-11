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


class FareTermsOut(BaseModel):
    brand: str
    refundable: bool
    checked_bags: int
    cabin_bags: int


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
