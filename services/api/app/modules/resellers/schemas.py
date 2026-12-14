from datetime import date, datetime
from decimal import Decimal
from typing import ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, model_validator

from app.core.money import CurrencyAmounts
from app.modules.partners.schemas import Address

DownstreamType = Literal["sub_agent", "sub_reseller", "corporate_client"]


class TermsOverride(BaseModel):
    """A different rate for one carrier and/or route. The most specific match wins (carrier + origin +
    destination beats carrier only); trips matching no override use the base rate."""
    carrier: str | None = Field(None, pattern=r"^[A-Z0-9]{2}$", description="IATA airline code, e.g. BA")
    origin: str | None = Field(None, pattern=r"^[A-Z]{3}$")
    destination: str | None = Field(None, pattern=r"^[A-Z]{3}$")
    markup_percent: Decimal = Field(Decimal(0), ge=0, le=50, decimal_places=4)
    markup_fixed: Decimal = Field(Decimal(0), ge=0, le=10000, decimal_places=2)

    @model_validator(mode="after")
    def _scoped(self) -> "TermsOverride":
        if not (self.carrier or self.origin or self.destination):
            raise ValueError("An override needs a carrier, an origin or a destination")
        return self


class ResellerTermsIn(BaseModel):
    markup_percent: Decimal = Field(Decimal(0), ge=0, le=50, decimal_places=4,
                                    description="Percent of your own cost for each sale below you")
    markup_fixed: Decimal = Field(Decimal(0), ge=0, le=10000, decimal_places=2,
                                  description="Fixed amount in your currency, per passenger or per booking")
    per_passenger: bool = True
    note: str | None = Field(None, max_length=500)
    overrides: list[TermsOverride] = Field(default_factory=list, max_length=50,
                                           description="Carrier- or route-specific rates")

    @model_validator(mode="after")
    def _distinct(self) -> "ResellerTermsIn":
        keys = [(o.carrier, o.origin, o.destination) for o in self.overrides]
        if len(set(keys)) != len(keys):
            raise ValueError("Each carrier/route combination can have only one override")
        return self


class ResellerTermsOut(BaseModel):
    id: UUID
    markup_percent: Decimal
    markup_fixed: Decimal
    per_passenger: bool
    overrides: list[TermsOverride] = Field(default_factory=list)
    currency: str
    note: str | None
    effective_from: datetime
    effective_to: datetime | None
    created_by_name: str | None


class DownstreamPartner(BaseModel):
    partner_id: UUID
    partner_code: str
    name: str
    partner_type: str
    status: str
    relationship_id: UUID
    relationship_type: str
    depth: int = Field(description="1: directly below you; 2: below one of your partners")
    parent_partner_id: UUID
    parent_name: str
    account_reference: str | None = Field(description="Your reference for a partner directly below you")
    terms: ResellerTermsOut | None = Field(description="Your current terms; only for partners directly below you")
    created_at: datetime
    allow_branding: bool | None = Field(None, description="It may put its own brand on its customers' documents "
                                                          "and emails; only for partners directly below you")


class UpstreamPartner(BaseModel):
    """A partner above you: you buy through it, so its markup is included in your net."""
    partner_code: str
    name: str
    depth: int = Field(description="1: your direct parent")
    relationship_type: str | None = Field(description="Your relationship to your direct parent")
    terms: ResellerTermsOut | None = Field(description="Your direct parent's current terms for you")


class NetworkOut(BaseModel):
    partner_id: UUID
    name: str
    currency: str
    can_manage: bool
    hierarchy_enabled: bool = Field(description="Staff have allowed this partner to have partners below it")
    can_refer: bool = Field(description="You may add another level below you")
    upstream: list[UpstreamPartner]
    downstream: list[DownstreamPartner]


class DownstreamCreate(BaseModel):
    """Refer a new partner to sell below you. Staff still verify and activate it."""
    relationship_type: DownstreamType
    legal_name: str = Field(min_length=2, max_length=200)
    trading_name: str | None = Field(None, max_length=200)
    country: str = Field(pattern=r"^[A-Z]{2}$")
    contact_name: str = Field(min_length=2, max_length=120)
    contact_email: EmailStr
    contact_phone: str | None = Field(None, max_length=40)
    registration_number: str | None = Field(None, max_length=60)
    iata_number: str | None = Field(None, max_length=20)
    address: Address = Field(default_factory=Address)
    account_reference: str | None = Field(None, max_length=60)
    terms: ResellerTermsIn = Field(default_factory=ResellerTermsIn)
    allow_branding: bool = Field(False, description="Let it put its own brand (logo, name, colour, contact details) "
                                                    "on its customers' documents and emails instead of yours")
    message: str | None = Field(None, max_length=2000, description="Note for the platform's review team")


class DownstreamUpdate(BaseModel):
    """Only the fields given are changed."""
    account_reference: str | None = Field(None, max_length=60)
    allow_branding: bool | None = Field(None, description="Allow or withdraw its own branding")


# ---------------------------------------------------------------- reporting --
class DownstreamBooking(CurrencyAmounts, BaseModel):
    """A downstream sale, without traveller, customer or the seller's own margin."""
    money_fields: ClassVar[tuple[str, ...]] = ("net_amount", "my_markup_amount")
    id: UUID
    reference: str
    status: str
    created_at: datetime
    ticketed_at: datetime | None
    partner_id: UUID
    partner_code: str
    partner_name: str
    depth: int
    downstream_reference: str | None
    route: str
    departure_at: datetime | None
    passengers: int
    currency: str
    net_amount: Decimal = Field(description="What the selling partner paid for it")
    my_markup_amount: Decimal = Field(description="Your markup in it")
    my_markup_status: str | None = Field(description="earned or paid once ticketed")


class StatementLine(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("net_sales", "my_markup")
    partner_id: UUID
    partner_code: str
    partner_name: str
    depth: int
    bookings: int
    passengers: int
    net_sales: Decimal
    my_markup: Decimal
    currency: str


class StatementOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("net_sales", "my_markup", "earned_unpaid", "paid")
    date_from: date
    date_to: date
    currency: str
    bookings: int
    net_sales: Decimal
    my_markup: Decimal
    earned_unpaid: Decimal = Field(description="Markup in this period not yet paid to your wallet")
    paid: Decimal = Field(description="Markup in this period already paid to your wallet")
    lines: list[StatementLine]
