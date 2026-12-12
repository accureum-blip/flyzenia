"""Schemas for API distribution: console management (/v1/...) and the public API (/api/v1/...)."""

import ipaddress
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.core.money import CurrencyAmounts
from app.modules.bookings.schemas import ContactIn, ItemOut, PassengerIn
from app.modules.whitelabel.schemas import EmailStr

Scope = Literal["search", "bookings.read", "bookings.write", "bookings.cancel"]
SCOPES: tuple[str, ...] = ("search", "bookings.read", "bookings.write", "bookings.cancel")
EventType = Literal["booking.confirmed", "booking.ticketed", "booking.cancelled", "booking.failed",
                    "booking.payment_failed", "booking.expired"]
EVENT_TYPES: tuple[str, ...] = ("booking.confirmed", "booking.ticketed", "booking.cancelled", "booking.failed",
                                "booking.payment_failed", "booking.expired")
Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]


# ------------------------------------------------------------------- plans --
class ApiPlanIn(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,39}$")
    name: str = Field(min_length=2, max_length=80)
    description: str | None = Field(None, max_length=500)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    monthly_fee: Money
    included_requests: int = Field(0, ge=0, le=1_000_000_000)
    overage_per_1000: Money = Decimal(0)
    booking_fee: Money = Decimal(0)
    requests_per_minute: int = Field(ge=1, le=100_000)
    searches_per_day: int | None = Field(None, ge=1, le=10_000_000)


class ApiPlanUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=80)
    description: str | None = Field(None, max_length=500)
    is_active: bool | None = None


class ApiPlanOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("monthly_fee", "overage_per_1000", "booking_fee")
    id: UUID
    code: str
    name: str
    description: str | None
    currency: str
    monthly_fee: Decimal
    included_requests: int
    overage_per_1000: Decimal
    booking_fee: Decimal
    requests_per_minute: int
    searches_per_day: int | None
    is_active: bool
    subscribers: int


class ApiSubscriptionOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("monthly_fee", "overage_per_1000", "booking_fee")
    id: UUID
    plan_code: str
    plan_name: str
    currency: str
    monthly_fee: Decimal
    included_requests: int
    overage_per_1000: Decimal
    booking_fee: Decimal
    requests_per_minute: int
    searches_per_day: int | None
    starts_on: date
    ends_on: date | None


class PlanChange(BaseModel):
    plan_code: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,39}$")


# ----------------------------------------------------------------- clients --
def _check_networks(value: list[str] | None) -> list[str] | None:
    if value is None:
        return None
    out = []
    for v in value:
        try:
            out.append(str(ipaddress.ip_network(v.strip(), strict=False)))
        except ValueError as exc:
            raise ValueError(f"'{v}' is not an IP address or network") from exc
    return out


class ApiClientCreate(BaseModel):
    partner_id: UUID
    name: str = Field(min_length=2, max_length=80)
    contact_email: EmailStr
    plan_code: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,39}$")
    allowed_ips: list[str] | None = Field(None, max_length=20,
                                          description="Addresses or CIDR networks; empty means any address")

    _ips = field_validator("allowed_ips")(_check_networks)


class ApiClientUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=80)
    contact_email: EmailStr | None = None
    allowed_ips: list[str] | None = Field(None, max_length=20)

    _ips = field_validator("allowed_ips")(_check_networks)


class ClientStatusChange(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class ApiKeyIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    environment: Literal["live", "test"] = Field(
        "live", description="test: a sandbox key (mock supplier, simulated bookings, nothing charged or billed)")
    scopes: list[Scope] = Field(min_length=1)
    expires_on: date | None = Field(None, description="Last day the key works (UTC)")


class ApiKeyOut(BaseModel):
    id: UUID
    name: str
    prefix: str
    environment: Literal["live", "test"] = "live"
    scopes: list[str]
    expires_at: datetime | None
    last_used_at: datetime | None
    last_used_ip: str | None
    revoked_at: datetime | None
    created_at: datetime
    status: Literal["active", "expired", "revoked"]


class ApiKeyCreated(ApiKeyOut):
    key: str = Field(description="The full key. It is shown once and cannot be retrieved later.")


class UsageDay(BaseModel):
    day: date
    requests: int
    searches: int
    bookings: int
    rejected: int


class ApiClientSummary(BaseModel):
    id: UUID
    name: str
    partner_id: UUID
    partner_name: str
    status: Literal["active", "suspended"]
    plan_code: str | None
    plan_name: str | None
    active_keys: int
    requests_this_month: int
    created_at: datetime


class ApiClientDetail(ApiClientSummary):
    contact_email: str
    status_reason: str | None
    allowed_ips: list[str]
    partner_status: str
    subscription: ApiSubscriptionOut | None
    keys: list[ApiKeyOut]
    usage: list[UsageDay]


# ---------------------------------------------------------------- webhooks --
class WebhookIn(BaseModel):
    url: str = Field(max_length=500, pattern=r"^https?://\S+$")
    description: str | None = Field(None, max_length=200)
    events: list[EventType] = Field(min_length=1)


class WebhookUpdate(BaseModel):
    url: str | None = Field(None, max_length=500, pattern=r"^https?://\S+$")
    description: str | None = Field(None, max_length=200)
    events: list[EventType] | None = Field(None, min_length=1)
    status: Literal["active", "disabled"] | None = None


class WebhookOut(BaseModel):
    id: UUID
    url: str
    description: str | None
    events: list[str]
    status: Literal["active", "disabled"]
    created_at: datetime
    pending: int
    failed: int
    consecutive_failures: int = Field(0, description="Deliveries in a row that failed for good")
    disabled_reason: str | None = None
    disabled_at: datetime | None = None


class WebhookCreated(WebhookOut):
    secret: str = Field(description="Signing secret. It is shown once; rotate it to get a new one.")


class DeliveryOut(BaseModel):
    id: UUID
    event_id: UUID
    event_type: str
    endpoint_id: UUID
    url: str
    booking_reference: str | None
    status: Literal["pending", "delivered", "failed"]
    attempts: int
    next_attempt_at: datetime
    last_status_code: int | None
    last_error: str | None
    delivered_at: datetime | None
    created_at: datetime


# ------------------------------------------------------------------- bills --
class ApiBillOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("subscription_fee", "request_fees", "booking_fees", "total")
    id: UUID
    bill_number: str
    api_client_id: UUID
    client_name: str
    partner_id: UUID
    partner_name: str
    period_from: date
    period_to: date
    issue_date: date
    due_date: date
    currency: str
    subscription_fee: Decimal
    requests: int
    billable_requests: int
    request_fees: Decimal
    bookings: int
    booking_fees: Decimal
    total: Decimal
    status: Literal["open", "paid", "overdue"]
    paid_at: datetime | None
    paid_reference: str | None


class ApiBillRun(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    api_client_id: UUID | None = None


class ApiBillPaid(BaseModel):
    reference: str = Field(min_length=2, max_length=100)


# ============================================================= public API ==
class ApiMe(BaseModel):
    client_id: UUID
    client_name: str
    partner_name: str
    currency: str
    key_prefix: str
    scopes: list[str]
    plan_code: str | None
    requests_per_minute: int
    searches_per_day: int | None
    usage_today: UsageDay
    sandbox: bool = Field(False, description="A test key: mock supplier, simulated bookings, nothing billed")


class ApiBookingCreate(BaseModel):
    offer_id: UUID
    expected_total: Decimal = Field(gt=0, description="The total you showed the traveller; a mismatch returns 409")
    passengers: list[PassengerIn] = Field(min_length=1, max_length=9)
    contact: ContactIn
    client_reference: str | None = Field(None, max_length=60, description="Your own reference for this booking")


class ApiPayment(BaseModel):
    method: Literal["wallet", "credit", "card"]
    payment_token: str | None = Field(None, max_length=200, description="Card token (method card only)")


class ApiCancel(BaseModel):
    reason: str | None = Field(None, max_length=300)


class ApiPassengerOut(BaseModel):
    passenger_type: str
    given_name: str
    family_name: str
    ticket_number: str | None


class ApiPaymentOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("amount",)
    method: str
    status: str
    currency: str
    amount: Decimal


class ApiBooking(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("total_amount", "refund_amount")
    id: UUID
    reference: str
    client_reference: str | None
    status: str
    currency: str
    total_amount: Decimal
    contact_email: str
    supplier_reference: str | None
    payment_deadline: datetime
    created_at: datetime
    confirmed_at: datetime | None
    ticketed_at: datetime | None
    cancelled_at: datetime | None
    cancellation_reason: str | None
    failure_reason: str | None
    refund_status: str
    refund_amount: Decimal | None
    can_pay: bool
    can_cancel: bool
    itinerary: list[ItemOut]
    passengers: list[ApiPassengerOut]
    payments: list[ApiPaymentOut]


class ApiBookingSummary(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("total_amount",)
    id: UUID
    reference: str
    client_reference: str | None
    status: str
    currency: str
    total_amount: Decimal
    created_at: datetime


# ----------------------------------------------------------------- requests --
class AccessRequestIn(BaseModel):
    kind: Literal["new_client", "plan_change"]
    plan_code: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,39}$")
    api_client_id: UUID | None = Field(None, description="plan_change: the client to move")
    client_name: str | None = Field(None, min_length=2, max_length=80, description="new_client: its name")
    contact_email: EmailStr | None = Field(None, description="new_client: technical contact")
    note: str | None = Field(None, max_length=1000)


class AccessRequestOut(BaseModel):
    id: UUID
    partner_id: UUID
    partner_name: str
    kind: Literal["new_client", "plan_change"]
    api_client_id: UUID | None
    current_client_name: str | None
    current_plan_code: str | None
    plan_code: str
    client_name: str | None
    contact_email: str | None
    note: str | None
    status: Literal["pending", "approved", "declined", "withdrawn"]
    decision_note: str | None
    decided_at: datetime | None
    requested_by_email: str | None
    created_at: datetime


class AccessDecision(BaseModel):
    approve: bool
    note: str | None = Field(None, max_length=500)
