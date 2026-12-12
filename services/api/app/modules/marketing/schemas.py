from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.modules.search.schemas import OfferOut

ChannelKind = Literal["metasearch", "affiliate", "campaign"]
CODE = r"^[a-z0-9][a-z0-9-]{1,39}$"


class ChannelIn(BaseModel):
    code: str = Field(pattern=CODE)
    name: str = Field(min_length=2, max_length=80)
    kind: ChannelKind = "metasearch"
    cpa_percent: Decimal = Field(Decimal(0), ge=0, le=50, decimal_places=2)
    attribution_days: int = Field(30, ge=1, le=90)
    feed_requests_per_minute: int = Field(120, ge=1, le=100000)
    max_offers: int = Field(20, ge=1, le=100)
    notes: str | None = Field(None, max_length=500)


class ChannelUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=80)
    cpa_percent: Decimal | None = Field(None, ge=0, le=50, decimal_places=2)
    attribution_days: int | None = Field(None, ge=1, le=90)
    feed_requests_per_minute: int | None = Field(None, ge=1, le=100000)
    max_offers: int | None = Field(None, ge=1, le=100)
    notes: str | None = Field(None, max_length=500)
    brand_self_serve: bool | None = Field(None, description="Brands may switch this channel on for themselves")


class ChannelSwitch(BaseModel):
    is_enabled: bool


class ScopeIn(BaseModel):
    """tenant: a brand (UUID); airport: an IATA code. A brand must be switched on explicitly; an airport switched off
    excludes routes from or to it."""
    scope_type: Literal["tenant", "airport"]
    scope_value: str = Field(min_length=3, max_length=36)
    is_enabled: bool

    @model_validator(mode="after")
    def _check(self) -> "ScopeIn":
        if self.scope_type == "tenant":
            self.scope_value = str(UUID(self.scope_value))
        else:
            self.scope_value = self.scope_value.strip().upper()
            if len(self.scope_value) != 3 or not self.scope_value.isalpha():
                raise ValueError("airport must be a three-letter IATA code")
        return self


class ScopeOut(BaseModel):
    id: UUID
    scope_type: str
    scope_value: str
    label: str | None = Field(description="Brand name for tenant scopes")
    is_enabled: bool
    created_at: datetime


class CampaignIn(BaseModel):
    code: str = Field(pattern=CODE)
    name: str = Field(min_length=2, max_length=80)
    starts_on: date | None = None
    ends_on: date | None = None

    @model_validator(mode="after")
    def _check(self) -> "CampaignIn":
        if self.starts_on and self.ends_on and self.ends_on < self.starts_on:
            raise ValueError("ends_on is before starts_on")
        return self


class CampaignUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=80)
    starts_on: date | None = None
    ends_on: date | None = None
    is_active: bool | None = None


class CampaignOut(BaseModel):
    id: UUID
    channel_id: UUID
    code: str
    name: str
    starts_on: date | None
    ends_on: date | None
    is_active: bool
    created_at: datetime


class ChannelOut(BaseModel):
    id: UUID
    code: str
    name: str
    kind: str
    is_enabled: bool
    feed_token_prefix: str | None
    feed_requests_per_minute: int
    max_offers: int
    cpa_percent: Decimal
    attribution_days: int
    notes: str | None
    brand_self_serve: bool = False
    created_at: datetime
    updated_at: datetime
    clicks_30d: int
    bookings_30d: int


class ChannelDetail(ChannelOut):
    scopes: list[ScopeOut]
    campaigns: list[CampaignOut]


class FeedTokenCreated(BaseModel):
    channel: ChannelDetail
    feed_token: str = Field(description="Shown once. Send it in the X-Feed-Token header.")


class BrandOut(BaseModel):
    id: UUID
    code: str
    name: str
    kind: str
    domain: str


class LinkIn(BaseModel):
    """A campaign link to a storefront page. With search criteria it lands on the results page."""
    tenant_id: UUID
    campaign_id: UUID | None = None
    path: str = Field("/", max_length=200, pattern=r"^/[A-Za-z0-9/_\-]*$")
    origin: str | None = Field(None, pattern=r"^[A-Z]{3}$")
    destination: str | None = Field(None, pattern=r"^[A-Z]{3}$")
    departure_date: date | None = None
    return_date: date | None = None


class LinkOut(BaseModel):
    url: str
    tenant_id: UUID
    campaign_id: UUID | None


# ------------------------------------------------------------------- feed --
class FeedOffer(OfferOut):
    deeplink: str = Field(description="Send the traveller here; valid until the offer expires")


class FeedResponse(BaseModel):
    channel: str
    site: str
    currency: str
    search_id: UUID
    offers: list[FeedOffer]


# ----------------------------------------------------------------- clicks --
class ClickIn(BaseModel):
    token: str = Field(min_length=10, max_length=2000)
    visitor_ip: str | None = Field(None, max_length=64, description="Hashed before storage; analytics only")
    user_agent: str | None = Field(None, max_length=300)


class ClickOut(BaseModel):
    recorded: bool
    click_id: UUID | None
    attribution: str | None = Field(description="Store as the fz_attr cookie and send back as X-Attribution")
    max_age_seconds: int
    redirect: str = Field(description="Storefront path to send the visitor to")
    currency: str | None = Field(None, description="Show prices in this currency (the one the partner displayed)")


# ---------------------------------------------------------------- reports --
class ReportRow(BaseModel):
    key: str
    label: str
    clicks: int
    bookings: int
    conversions: int
    cancellations: int
    currency: str | None
    booked_amount: Decimal
    converted_amount: Decimal
    cost: Decimal
    conversion_rate: float | None = Field(description="Bookings per click")
    unconverted: int = Field(0, description="Events in other currencies with no exchange rate, left out of amounts")


class EventOut(BaseModel):
    id: UUID
    event_type: str
    channel_code: str
    campaign_code: str | None
    tenant_code: str
    booking_reference: str | None
    currency: str | None
    amount: Decimal | None
    cost: Decimal | None
    landing_path: str | None
    occurred_at: datetime



# ------------------------------------------------------------------ brands --
class BrandChannelOut(BaseModel):
    channel_id: UUID
    code: str
    name: str
    kind: str
    cpa_percent: Decimal
    active: bool = Field(description="The channel advertises this brand now")
    staff_setting: Literal["on", "off"] | None = Field(description="Set for this brand by the platform")
    self_serve: bool
    brand_choice: bool | None = Field(description="The brand's own choice: on, off, or none")
    can_switch_on: bool
    clicks_30d: int
    bookings_30d: int


class BrandChannelChoice(BaseModel):
    opted_in: bool | None = Field(description="true: on, false: off, null: back to the platform's setting")
