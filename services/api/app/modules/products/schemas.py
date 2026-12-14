"""Hotels, cars and cruises: search, offer and booking payloads (docs/AGENCY_CRM.md, part D)."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.modules.bookings.schemas import ContactIn, PassengerIn, SavedTravellerRef
from app.modules.search.schemas import OfferSourceOut, PriceOut

ProductName = Literal["hotel", "car", "cruise"]


class ProductSearchRequest(BaseModel):
    location: str = Field(min_length=3, max_length=3, description="City, airport or port code (3 letters)")
    start_date: date = Field(description="Check-in, pick-up or sailing date")
    end_date: date = Field(description="Check-out, drop-off or return date")
    adults: int = Field(1, ge=1, le=9)
    children: int = Field(0, ge=0, le=8)
    rooms: int = Field(1, ge=1, le=5, description="Hotels only")
    child_ages: list[int] = Field(default_factory=list, max_length=8,
                                  description="Age of each child (0-17), in order; default 8 each")
    end_location: str | None = Field(None, min_length=3, max_length=3,
                                     description="Cars: return the car at a different airport or city (one-way)")
    start_time: time = Field(time(10), description="Cars: pick-up time (local)")
    end_time: time = Field(time(10), description="Cars: drop-off time (local)")
    driver_age: int = Field(30, ge=18, le=99, description="Cars: the main driver's age")

    @field_validator("location", "end_location", mode="before")
    @classmethod
    def _upper(cls, v: object) -> object:
        v = v.strip().upper() if isinstance(v, str) else v
        return v or None

    @model_validator(mode="after")
    def _dates(self) -> "ProductSearchRequest":
        if self.start_date < datetime.now(UTC).date():
            raise ValueError("start_date must not be in the past")
        if self.end_date <= self.start_date:
            raise ValueError("end_date must be after start_date")
        if self.end_date - self.start_date > timedelta(days=60):
            raise ValueError("at most 60 days")
        if self.child_ages and len(self.child_ages) != self.children:
            raise ValueError("give one age per child")
        if any(not 0 <= a <= 17 for a in self.child_ages):
            raise ValueError("child ages are 0 to 17")
        if self.rooms > self.adults:
            raise ValueError("at least one adult per room")
        return self


class DepositOut(BaseModel):
    amount: Decimal = Field(description="Paid by card when booking")
    balance_amount: Decimal = Field(description="The rest of the total")
    balance_due_at: datetime = Field(description="The balance must be paid by then")


class ProductOfferOut(BaseModel):
    id: UUID
    product: ProductName
    name: str = Field(description="Hotel name, car model, or ship and itinerary")
    category: str
    location: str
    location_name: str
    end_location: str | None = Field(None, description="Cars: drop-off place when different (one-way)")
    start_at: datetime = Field(description="Check-in, pick-up or embarkation")
    end_at: datetime = Field(description="Check-out, drop-off or disembarkation")
    guests: dict[str, int]
    refundable: bool
    cancellation_policy: str
    features: list[str]
    facts: dict[str, Any] = Field(description="Supplier facts: address, check-in time, pick-up desk, cabin")
    price: PriceOut
    expires_at: datetime
    deposit: DepositOut | None = Field(None, description="Cruises: pay a deposit now and the balance later")
    source: OfferSourceOut | None = None


class ProductSearchResponse(BaseModel):
    search_id: UUID
    product: ProductName
    currency: str
    offers: list[ProductOfferOut]
    providers_queried: int
    providers_failed: int


class ProductPricedOfferOut(ProductOfferOut):
    price_changed: bool
    previous_total: Decimal | None = None


class ProductBookingCreate(BaseModel):
    offer_id: UUID
    expected_total: Decimal = Field(description="Total the customer agreed to; a different current price is rejected")
    guests: list[PassengerIn | SavedTravellerRef] = Field(min_length=1, max_length=17,
                                                         description="Everyone staying, driving or sailing; "
                                                                     "the first adult is the lead guest")
    contact: ContactIn
    save_travellers: bool = Field(False, description="Save newly entered guests to my account for next time")
    promo_code: str | None = Field(None, max_length=30, description="A promo code from the website's offers. "
                                   "Without one, the best automatic offer applies; agents get none")
