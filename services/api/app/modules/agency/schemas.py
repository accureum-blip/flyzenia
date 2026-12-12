from datetime import UTC, date, datetime
from decimal import Decimal
from typing import ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.core.money import CurrencyAmounts
from app.modules.bookings.schemas import NAME, BookingSummary, ContactIn, PassengerIn
from app.modules.bookings.schemas import SavedTravellerRef as SavedTravellerRef  # re-exported
from app.modules.search.schemas import OfferOut

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
PHONE_PATTERN = r"^\+?[0-9 ()-]{6,30}$"


# ------------------------------------------------------------- customers --
class CustomerIn(BaseModel):
    customer_type: Literal["individual", "company"] = "individual"
    full_name: str = Field(min_length=2, max_length=160)
    email: str | None = Field(None, max_length=254, pattern=EMAIL_PATTERN)
    phone: str | None = Field(None, max_length=30, pattern=PHONE_PATTERN)
    notes: str | None = Field(None, max_length=2000)


class CustomerUpdate(BaseModel):
    customer_type: Literal["individual", "company"] | None = None
    full_name: str | None = Field(None, min_length=2, max_length=160)
    email: str | None = Field(None, max_length=254, pattern=EMAIL_PATTERN)
    phone: str | None = Field(None, max_length=30, pattern=PHONE_PATTERN)
    notes: str | None = Field(None, max_length=2000)
    status: Literal["active", "closed"] | None = None


class TravellerIn(BaseModel):
    title: Literal["mr", "ms", "mrs", "mx", "dr", "miss", "mstr"] | None = None
    given_name: str = NAME
    family_name: str = NAME
    date_of_birth: date | None = None
    gender: Literal["female", "male", "unspecified"] = "unspecified"
    nationality: str | None = Field(None, pattern=r"^[A-Z]{2}$")
    document_type: Literal["passport", "national_id"] | None = None
    document_number: str | None = Field(None, min_length=5, max_length=20, pattern=r"^[A-Za-z0-9]+$")
    document_expiry: date | None = None
    document_country: str | None = Field(None, pattern=r"^[A-Z]{2}$")

    @model_validator(mode="after")
    def _check(self) -> "TravellerIn":
        if self.date_of_birth and self.date_of_birth >= datetime.now(UTC).date():
            raise ValueError("date_of_birth must be in the past")
        if self.document_number and not self.document_type:
            raise ValueError("document_type is required with document_number")
        return self


class TravellerOut(BaseModel):
    id: UUID
    title: str | None
    given_name: str
    family_name: str
    date_of_birth: date | None
    gender: str
    nationality: str | None
    document_type: str | None
    document_number_masked: str | None
    document_expiry: date | None
    document_country: str | None


class CustomerOut(BaseModel):
    id: UUID
    customer_type: str
    full_name: str
    email: str | None
    phone: str | None
    notes: str | None
    status: str
    created_at: datetime
    created_by_name: str | None
    traveller_count: int
    booking_count: int


class QuoteSummary(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("total_amount",)
    id: UUID
    reference: str
    status: Literal["open", "sent", "booked", "cancelled", "expired"]
    customer_id: UUID
    customer_name: str
    route: str
    departure_at: datetime | None
    currency: str
    total_amount: Decimal
    valid_until: datetime
    created_at: datetime
    created_by_name: str | None
    booking_id: UUID | None


class PartnerBookingSummary(BookingSummary):
    customer_name: str | None
    agent_name: str | None
    branch_name: str | None
    team_name: str | None


class CustomerDetail(CustomerOut):
    travellers: list[TravellerOut]
    bookings: list[PartnerBookingSummary]
    quotes: list[QuoteSummary]


# ---------------------------------------------------------------- quotes --
class QuoteCreate(BaseModel):
    offer_id: UUID
    customer_id: UUID
    notes: str | None = Field(None, max_length=2000, description="Shown to the customer on the quote")
    valid_hours: int = Field(48, ge=1, le=168, description="How long the quote is offered; the price is "
                                                            "re-checked with the airline when booking")


class QuoteOut(QuoteSummary):
    money_fields: ClassVar[tuple[str, ...]] = ("total_amount", "previous_total_amount")
    offer: OfferOut
    notes: str | None
    sent_at: datetime | None
    sent_to: str | None
    can_book: bool
    previous_total_amount: Decimal | None = Field(None, description="Price before the last refresh, if it changed")
    repriced_at: datetime | None = Field(None, description="When the price was last checked with the airline")


class QuoteReprice(BaseModel):
    notify: bool = Field(True, description="Email the customer if the quote was sent and the price changed")


class QuoteSend(BaseModel):
    email: str | None = Field(None, max_length=254, pattern=EMAIL_PATTERN)


# -------------------------------------------------------------- bookings --
class PartnerBookingCreate(BaseModel):
    """Book an offer (or a quote) for one of the partner's customers."""
    offer_id: UUID | None = None
    quote_id: UUID | None = None
    customer_id: UUID | None = Field(None, description="Required with offer_id; a quote already names its customer")
    expected_total: Decimal = Field(description="Total the customer agreed to; a different current price is rejected")
    passengers: list[PassengerIn | SavedTravellerRef] = Field(min_length=1, max_length=9)
    contact: ContactIn | None = Field(None, description="Defaults to the customer's email and phone")
    save_travellers: bool = Field(False, description="Add newly entered passengers to the customer's profile")
    downstream_reference: str | None = Field(
        None, max_length=60, description="Your own file reference; upstream partners see it on their statements")

    @model_validator(mode="after")
    def _source(self) -> "PartnerBookingCreate":
        if (self.offer_id is None) == (self.quote_id is None):
            raise ValueError("give exactly one of offer_id or quote_id")
        if self.offer_id is not None and self.customer_id is None:
            raise ValueError("customer_id is required when booking an offer")
        return self


class ItinerarySend(BaseModel):
    email: str | None = Field(None, max_length=254, pattern=EMAIL_PATTERN)


# ------------------------------------------------------------- dashboard --
class DashboardOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("sales_this_month",)
    currency: str
    bookings_this_month: int
    sales_this_month: Decimal
    awaiting_payment: int
    in_progress: int
    open_quotes: int
    customers: int
    recent_bookings: list[PartnerBookingSummary]
    scope_label: str
