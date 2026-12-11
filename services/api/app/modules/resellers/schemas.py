from datetime import date, datetime
from decimal import Decimal
from typing import ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

from app.core.money import CurrencyAmounts
from app.modules.partners.schemas import Address

DownstreamType = Literal["sub_agent", "sub_reseller"]


class ResellerTermsIn(BaseModel):
    markup_percent: Decimal = Field(Decimal(0), ge=0, le=50, decimal_places=4,
                                    description="Percent of your own cost for each sale below you")
    markup_fixed: Decimal = Field(Decimal(0), ge=0, le=10000, decimal_places=2,
                                  description="Fixed amount in your currency, per passenger or per booking")
    per_passenger: bool = True
    note: str | None = Field(None, max_length=500)


class ResellerTermsOut(BaseModel):
    id: UUID
    markup_percent: Decimal
    markup_fixed: Decimal
    per_passenger: bool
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
    message: str | None = Field(None, max_length=2000, description="Note for the platform's review team")


class DownstreamUpdate(BaseModel):
    account_reference: str | None = Field(None, max_length=60)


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
