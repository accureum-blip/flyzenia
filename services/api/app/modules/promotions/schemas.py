from datetime import date, datetime
from decimal import Decimal
from typing import ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.money import CurrencyAmounts

PromoProduct = Literal["flight", "hotel", "car", "cruise"]
CODE = r"^[A-Za-z0-9][A-Za-z0-9-]{2,29}$"
PLACE = r"^[A-Za-z]{3}$"


def _all_products() -> list[PromoProduct]:
    return ["flight", "hotel", "car", "cruise"]


def _places(v: list[str]) -> list[str]:
    return list(dict.fromkeys(x.strip().upper() for x in v if x.strip()))


class PromotionIn(BaseModel):
    """A promo code (with `code`) or an automatic offer (without). Discounts come off the trip price."""

    code: str | None = Field(None, pattern=CODE, description="Leave out for an offer applied automatically")
    name: str = Field(min_length=2, max_length=80, description="Shown to customers")
    description: str | None = Field(None, max_length=300)
    kind: Literal["percent", "fixed"]
    value: Decimal = Field(gt=0, description="Percent off, or an amount in `currency`")
    currency: str | None = Field(None, pattern=r"^[A-Z]{3}$",
                                 description="For fixed amounts, minimum spend and the cap; converted at today's rate")
    max_discount: Decimal | None = Field(None, gt=0, description="Cap for percentage discounts")
    min_spend: Decimal | None = Field(None, gt=0, description="Minimum trip price")
    products: list[PromoProduct] = Field(default_factory=_all_products, min_length=1)
    origins: list[str] = Field(default_factory=list, description="From these airports, cities or ports (empty: any)")
    destinations: list[str] = Field(default_factory=list, description="To these places (flights; empty: any)")
    travel_from: date | None = Field(None, description="Trips starting on or after")
    travel_to: date | None = Field(None, description="Trips starting on or before")
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    max_redemptions: int | None = Field(None, gt=0, description="Uses in total")
    per_customer_limit: int | None = Field(1, gt=0, description="Uses per customer (empty: unlimited)")
    first_booking_only: bool = False
    featured: bool = Field(False, description="Show it in the website's offers")

    @field_validator("code")
    @classmethod
    def _upper(cls, v: str | None) -> str | None:
        return v.upper() if v else None

    @field_validator("origins", "destinations")
    @classmethod
    def _codes(cls, v: list[str]) -> list[str]:
        out = _places(v)
        if any(len(x) != 3 or not x.isalpha() for x in out):
            raise ValueError("use 3-letter airport, city or port codes")
        return out

    @model_validator(mode="after")
    def _consistent(self) -> "PromotionIn":
        if self.kind == "percent" and self.value > 100:
            raise ValueError("a percentage cannot be more than 100")
        if self.kind == "fixed" and not self.currency:
            raise ValueError("fixed discounts need a currency")
        if (self.min_spend or self.max_discount) and not self.currency:
            raise ValueError("minimum spend and cap need a currency")
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        if self.travel_from and self.travel_to and self.travel_to < self.travel_from:
            raise ValueError("travel_to must not be before travel_from")
        return self


class PromotionUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=80)
    description: str | None = Field(None, max_length=300)
    status: Literal["active", "paused"] | None = None
    ends_at: datetime | None = None
    max_redemptions: int | None = Field(None, gt=0)
    featured: bool | None = None


class PromotionOut(BaseModel):
    id: UUID
    code: str | None
    name: str
    description: str | None
    kind: str
    value: Decimal
    currency: str | None
    max_discount: Decimal | None
    min_spend: Decimal | None
    products: list[str]
    origins: list[str]
    destinations: list[str]
    travel_from: date | None
    travel_to: date | None
    starts_at: datetime
    ends_at: datetime | None
    max_redemptions: int | None
    per_customer_limit: int | None
    first_booking_only: bool
    featured: bool
    status: str
    state: Literal["live", "scheduled", "ended", "paused", "used_up"]
    uses: int = Field(description="Bookings that used it (expired or unconfirmed bookings do not count)")
    discount_given: dict[str, Decimal] = Field(description="Discount given per currency")
    created_at: datetime


class RedemptionOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("amount", "total_amount")
    booking_id: UUID
    reference: str
    status: str
    email: str
    currency: str
    amount: Decimal
    total_amount: Decimal
    created_at: datetime


class PromoQuoteIn(BaseModel):
    offer_id: UUID
    product: PromoProduct = "flight"
    code: str | None = Field(None, max_length=30, description="Leave out to find an automatic offer")


class PromoQuote(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("discount_amount", "total_before", "total_after")
    applied: bool
    automatic: bool = False
    code: str | None = None
    name: str | None = None
    description: str | None = None
    currency: str
    discount_amount: Decimal = Decimal(0)
    total_before: Decimal
    total_after: Decimal


class PublicOffer(BaseModel):
    """A featured promotion for the website's offers section."""

    code: str | None
    name: str
    description: str | None
    kind: str
    value: Decimal
    currency: str | None
    products: list[str]
    origins: list[str]
    destinations: list[str]
    travel_from: date | None
    travel_to: date | None
    ends_at: datetime | None
    first_booking_only: bool
