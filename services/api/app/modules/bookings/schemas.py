from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.core.money import CurrencyAmounts

NAME = Field(min_length=1, max_length=60, pattern=r"^[A-Za-zÀ-ÖØ-öø-ÿ' -]+$")


class PassengerIn(BaseModel):
    passenger_type: Literal["adult", "child", "infant"]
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
    def _check(self) -> "PassengerIn":
        today = datetime.now(UTC).date()
        if self.passenger_type != "adult" and self.date_of_birth is None:
            raise ValueError("date_of_birth is required for children and infants")
        if self.date_of_birth and self.date_of_birth >= today:
            raise ValueError("date_of_birth must be in the past")
        if self.document_number and not self.document_type:
            raise ValueError("document_type is required with document_number")
        if self.document_expiry and self.document_expiry < today:
            raise ValueError("travel document has expired")
        return self


class ContactIn(BaseModel):
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    phone: str | None = Field(None, max_length=30, pattern=r"^\+?[0-9 ()-]{6,30}$")


class BookingFind(BaseModel):
    reference: str = Field(min_length=8, max_length=8, pattern=r"^[A-Za-z0-9]{8}$")
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
                       description="The contact email given when booking")


class SavedTravellerRef(BaseModel):
    """A traveller saved on the customer's profile; the stored passport number is used without being shown."""
    traveller_id: UUID
    passenger_type: Literal["adult", "child", "infant"]


class ExtraSelection(BaseModel):
    """A seat or bag from GET /v1/flights/offers/{offer_id}/extras."""
    service_id: str = Field(min_length=1, max_length=200)
    quantity: int = Field(1, ge=1, le=9)


class BookingCreate(BaseModel):
    offer_id: UUID
    expected_total: Decimal = Field(description="Total the customer agreed to, extras included; a different "
                                                "current price is rejected")
    passengers: list[PassengerIn | SavedTravellerRef] = Field(min_length=1, max_length=9)
    contact: ContactIn
    extras: list[ExtraSelection] = Field(default_factory=list, max_length=60,
                                         description="Seats and bags to buy with the flight")
    save_travellers: bool = Field(False, description="Save newly entered passengers to my account for next time")
    promo_code: str | None = Field(None, max_length=30, description="A promo code from the website's offers. "
                                   "Without one, the best automatic offer applies; agents get none")


class PaymentCreate(BaseModel):
    method: Literal["card", "wallet", "credit"] = Field(
        "card", description="card: the customer's card, for the total. "
                            "wallet / credit: partner funds, for the net amount")
    payment_token: str | None = Field(None, min_length=4, max_length=200,
                                      description="PSP token from the browser SDK, card only "
                                                  "(mock: tok_visa, tok_decline)")

    @model_validator(mode="after")
    def _token_for_card(self) -> "PaymentCreate":
        if self.method == "card" and not self.payment_token:
            raise ValueError("payment_token is required for card payments")
        return self


class BalancePayment(BaseModel):
    payment_token: str = Field(min_length=4, max_length=200,
                               description="PSP token from the browser SDK (mock: tok_visa, tok_decline)")


class CancelRequest(BaseModel):
    reason: str | None = Field(None, max_length=500)


class SegmentOut(BaseModel):
    carrier: str
    carrier_name: str
    flight_number: str
    origin: str
    destination: str
    departure_at: datetime
    arrival_at: datetime
    cabin: str


class ChangedJourneyOut(BaseModel):
    origin: str
    destination: str
    departure_at: datetime
    arrival_at: datetime
    duration_minutes: int
    segments: list[SegmentOut]


class ScheduleChangeOut(BaseModel):
    id: UUID
    status: Literal["pending", "accepted", "cancelled", "changed"]
    removed: list[ChangedJourneyOut] = Field(description="Flights the airline took away")
    added: list[ChangedJourneyOut] = Field(description="Flights the airline put in their place")
    can_accept: bool = Field(description="Pending, the booking is live and the airline allows accepting online")
    detected_at: datetime
    resolved_at: datetime | None


class StayOut(BaseModel):
    """A hotel stay, car rental or cruise cabin (empty for flights)."""
    name: str = Field(description="Hotel name, car model, or ship and itinerary")
    category: str
    location: str
    location_name: str
    end_location: str | None = Field(None, description="Cars: drop-off place when different (one-way)")
    features: list[str] = Field(default_factory=list)
    cancellation_policy: str | None = None
    facts: dict[str, Any] = Field(default_factory=dict,
                                  description="Supplier facts for the voucher: address, check-in time, pick-up desk")


class ItemOut(BaseModel):
    sequence: int
    product_type: str = Field("flight", description="flight, hotel, car or cruise")
    origin: str | None
    destination: str | None
    departure_at: datetime | None = Field(description="Departure, check-in, pick-up or embarkation")
    arrival_at: datetime | None = Field(description="Arrival, check-out, drop-off or disembarkation")
    segments: list[SegmentOut]
    fare_brand: str | None
    refundable: bool | None
    stay: StayOut | None = None


class PassengerOut(BaseModel):
    id: UUID
    passenger_type: str
    title: str | None
    given_name: str
    family_name: str
    date_of_birth: date | None
    document_type: str | None
    document_number_masked: str | None
    ticket_number: str | None


class ExtraOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("amount",)
    kind: Literal["bag", "seat"]
    passenger_id: UUID
    description: str
    journey_index: int | None
    segment_index: int | None
    seat: str | None
    quantity: int
    currency: str
    amount: Decimal


class PaymentOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("amount", "captured_amount", "refunded_amount")
    id: UUID
    method: str
    status: str
    currency: str
    amount: Decimal
    captured_amount: Decimal
    refunded_amount: Decimal
    failure_code: str | None
    failure_message: str | None
    created_at: datetime
    purpose: str = Field("full", description="full, deposit or balance (cruises booked on a deposit)")


class HistoryOut(BaseModel):
    from_status: str | None
    to_status: str
    occurred_at: datetime
    reason: str | None


class CommercialOut(BaseModel):
    """Internal pricing snapshot; only returned to users with pricing.read."""

    supplier_currency: str
    supplier_amount: Decimal
    fx_rate: Decimal
    base_amount: Decimal
    markup_amount: Decimal
    fees_amount: Decimal
    total_amount: Decimal
    discount_amount: Decimal
    agency_markup_amount: Decimal
    commission_amount: Decimal
    applied_rules: list[dict[str, Any]]
    reseller_markup_amount: Decimal = Decimal(0)
    extras_amount: Decimal = Decimal(0)


class BookingSummary(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("total_amount",)
    id: UUID
    reference: str
    status: str
    sales_channel: str
    currency: str
    total_amount: Decimal
    product: str = "flight"
    title: str | None = Field(None, description="Hotel, car or cruise name (empty for flights)")
    origin: str | None
    destination: str | None
    departure_at: datetime | None
    lead_passenger: str | None
    contact_email: str
    created_at: datetime
    provider_name: str | None = Field(None, description="API connection that holds the booking (staff only)")
    balance_due_at: datetime | None = Field(None, description="Cruises: an unpaid balance is due by then")
    supplier_reference: str | None = Field(None, description="Airline PNR or supplier confirmation number")
    ends_at: datetime | None = Field(None, description="When the trip ends (last arrival, check-out or drop-off)")
    travellers: int = 0
    paid: bool = Field(False, description="Something has been paid, so a receipt is available")


class PaymentOption(BaseModel):
    method: Literal["card", "wallet", "credit"]
    amount: Decimal = Field(description="What this method is charged: the total for card, the net for partner funds")


class PartnerPricingOut(CurrencyAmounts, BaseModel):
    """Shown to members of the partner that made the booking."""

    money_fields: ClassVar[tuple[str, ...]] = ("net_amount", "agency_markup_amount", "commission_amount")
    currency: str
    net_amount: Decimal
    agency_markup_amount: Decimal
    commission_amount: Decimal
    commission_status: str | None = Field(description="earned, paid or reversed once ticketed")


class CostAllocationOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("amount",)
    cost_centre_id: UUID
    cost_centre_code: str
    cost_centre_name: str
    project_code: str | None
    percent: Decimal
    currency: str
    amount: Decimal


class CorporateTripOut(BaseModel):
    """Corporate bookings: who travels, the policy check, the approval and the cost split."""

    employee_id: UUID
    employee_name: str
    department_name: str | None
    approval_id: UUID | None
    approval_status: str | None = Field(description="not_required, pending, approved, rejected, expired, cancelled")
    in_policy: bool | None
    violations: list[dict[str, str]]
    traveller_reason: str | None
    approver_name: str | None = Field(description="null while pending: any company approver may decide")
    decided_by_name: str | None
    decided_at: datetime | None
    decision_note: str | None
    can_decide: bool
    can_withdraw: bool
    allocations: list[CostAllocationOut]


class BookingDepositOut(BaseModel):
    amount: Decimal = Field(description="Deposit, paid when booking")
    balance_amount: Decimal
    balance_due_at: datetime
    balance_paid_at: datetime | None
    overdue: bool = Field(description="The due date has passed and the balance is unpaid")


class BookingOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("total_amount", "customer_refund_amount", "promo_discount_amount")
    id: UUID
    reference: str
    status: str
    sales_channel: str
    tenant_id: UUID
    product: str = Field("flight", description="flight, hotel, car or cruise")
    currency: str
    total_amount: Decimal
    contact_email: str
    contact_phone: str | None
    provider_code: str
    provider_name: str | None = Field(None, description="API connection that holds the booking (staff only)")
    supplier_reference: str | None
    offer_expires_at: datetime
    created_at: datetime
    confirmed_at: datetime | None
    ticketed_at: datetime | None
    cancelled_at: datetime | None
    cancellation_reason: str | None
    failure_reason: str | None
    supplier_refund_status: str
    customer_refund_status: str
    customer_refund_amount: Decimal | None
    items: list[ItemOut]
    passengers: list[PassengerOut]
    extras: list[ExtraOut] = Field(default_factory=list, description="Seats and bags bought with the booking")
    schedule_changes: list[ScheduleChangeOut] = Field(default_factory=list,
                                                      description="Airline changes to the itinerary, newest first")
    payments: list[PaymentOut]
    history: list[HistoryOut]
    commercial: CommercialOut | None
    can_pay: bool
    can_cancel: bool
    deposit: BookingDepositOut | None = Field(None, description="Cruises: paid as a deposit now and a balance later")
    promotion: str | None = Field(None, description="The promo code (or offer name) the website applied")
    promo_discount_amount: Decimal = Field(Decimal(0), description="Taken off the price by `promotion`; "
                                          "total_amount is after it")
    can_pay_balance: bool = False
    # Who sold it (B2B); empty for B2C.
    customer_id: UUID
    customer_name: str | None = None
    partner_id: UUID | None = None
    branch_name: str | None = None
    team_name: str | None = None
    booked_by_name: str | None = None
    quote_id: UUID | None = None
    downstream_reference: str | None = Field(None, description="The selling partner's own file reference")
    partner_pricing: PartnerPricingOut | None = None
    payment_options: list[PaymentOption] = Field(default_factory=list)
    corporate: CorporateTripOut | None = None
