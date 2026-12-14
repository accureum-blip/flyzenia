from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, ClassVar, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field, field_validator

from app.core.money import CurrencyAmounts
from app.modules.bookings.schemas import ContactIn, PassengerIn, SavedTravellerRef

HEX = r"^#[0-9a-fA-F]{6}$"
# Plain pattern (not EmailStr): brands and their staff may use any domain, including reserved test domains.
EmailStr = Annotated[str, Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
                     AfterValidator(lambda v: v.strip().lower())]
CURRENCY = r"^[A-Z]{3}$"
Product = Literal["flights", "hotels", "cars", "cruises"]
PRODUCTS: tuple[str, ...] = ("flights", "hotels", "cars", "cruises")
# Products that can be searched and booked today; the others can be allowed ahead of launch.
BOOKABLE: tuple[str, ...] = ("flights",)
Font = Literal["sans", "serif", "rounded"]
TenantStatus = Literal["pending", "active", "suspended", "closed"]
ThemeLayout = Literal["horizon", "split", "spotlight", "minimal", "magazine"]
ThemeFont = Literal["sans", "serif", "rounded", "geometric", "condensed"]
ThemeRadius = Literal["sharp", "soft", "round"]
ThemeSurface = Literal["light", "warm", "cool"]
ThemeHeader = Literal["light", "brand", "dark"]


# ----------------------------------------------------------------- public --
class PublicBranding(BaseModel):
    display_name: str
    tagline: str | None
    logo_url: str | None
    primary_color: str
    accent_color: str
    font: Font
    hero_heading: str | None
    hero_text: str | None
    footer_text: str | None
    support_email: str | None
    support_phone: str | None
    terms_url: str | None
    privacy_url: str | None


class ThemeStyle(BaseModel):
    """How a theme looks: suggested colours, fonts, corners, page background and header."""

    primary: str = Field(pattern=HEX)
    accent: str = Field(pattern=HEX)
    font: ThemeFont
    radius: ThemeRadius
    surface: ThemeSurface
    header: ThemeHeader


class PublicTheme(BaseModel):
    code: str
    name: str
    layout: ThemeLayout
    style: ThemeStyle


class CrmSite(BaseModel):
    """Which brand a CRM address (<website>/crm) belongs to: shown on its sign-in page, and only that brand's
    team may sign in there. Answers for brands that are not live yet, so they can set up before launch."""

    id: UUID
    code: str
    name: str
    kind: str
    status: str
    display_name: str
    logo_url: str | None
    primary_color: str


class PublicTenant(BaseModel):
    """What a storefront needs to render a brand. No commercial or contact data beyond what customers see."""

    id: UUID
    code: str
    name: str
    kind: str
    default_currency: str
    default_locale: str
    currencies: list[str]
    products: list[str]
    customer_signup: bool
    branding: PublicBranding
    theme: PublicTheme | None = Field(None, description="The website theme: homepage layout and style")
    previewing: bool = Field(False, description="True when `theme` is a preview, not the brand's chosen theme")


# --------------------------------------------------------------- branding --
class BrandingIn(BaseModel):
    display_name: str = Field(min_length=2, max_length=80)
    tagline: str | None = Field(None, max_length=160)
    primary_color: str = Field("#0369a1", pattern=HEX)
    accent_color: str = Field("#f59e0b", pattern=HEX)
    font: Font = "sans"
    hero_heading: str | None = Field(None, max_length=120)
    hero_text: str | None = Field(None, max_length=400)
    footer_text: str | None = Field(None, max_length=400)
    support_email: EmailStr | None = None
    support_phone: str | None = Field(None, max_length=40)
    terms_url: str | None = Field(None, max_length=300, pattern=r"^https?://\S+$")
    privacy_url: str | None = Field(None, max_length=300, pattern=r"^https?://\S+$")

    @field_validator("primary_color", "accent_color")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class SettingsIn(BaseModel):
    default_currency: str = Field(pattern=CURRENCY)
    currencies: list[str] = Field(min_length=1, max_length=10, description="Selling currencies, default included")
    products: list[Product] = Field(min_length=1)
    customer_signup: bool = True

    @field_validator("currencies")
    @classmethod
    def _currencies(cls, v: list[str]) -> list[str]:
        out = list(dict.fromkeys(c.strip().upper() for c in v))
        if any(len(c) != 3 or not c.isalpha() for c in out):
            raise ValueError("currencies are 3-letter ISO codes")
        return out


class BrandSettings(BaseModel):
    default_currency: str
    currencies: list[str]
    products: list[str]
    customer_signup: bool
    allowed_products: list[str] = Field(description="Products the platform lets this brand sell")


class AllowedProductsIn(BaseModel):
    allowed_products: list[Product] = Field(min_length=1, description="Products this brand may sell")


class AgencySupplierOut(BaseModel):
    provider_id: UUID
    code: str
    name: str
    product: str
    allowed: bool = Field(description="The platform lets this brand use the supplier")
    brand_enabled: bool = Field(description="The brand has it switched on (only meaningful when allowed)")


class AgencySupplierIn(BaseModel):
    allowed: bool


# ---------------------------------------------------------------- domains --
class DomainIn(BaseModel):
    domain: str = Field(min_length=4, max_length=253)


class DnsRecord(BaseModel):
    type: Literal["A", "CNAME", "TXT"]
    name: str
    value: str
    alternative: bool = Field(False, description="Use instead of the A record (for a subdomain such as www)")


class DomainOut(BaseModel):
    id: UUID
    domain: str
    kind: Literal["platform", "custom"]
    status: Literal["requested", "rejected", "pending", "verified", "failed"] = Field(
        description="requested: waiting for platform approval; rejected: see review_note; pending: approved, "
                    "waiting for the DNS records")
    is_primary: bool
    verified_at: datetime | None
    last_checked_at: datetime | None
    check_attempts: int
    last_error: str | None
    created_at: datetime
    dns_records: list[DnsRecord] = Field(description="What the brand must publish (custom domains)")
    certificate: Literal["not_applicable", "waiting", "active", "expiring", "error"] = Field(
        "not_applicable", description="HTTPS certificate at the edge (custom domains)")
    certificate_expires_at: datetime | None = None
    certificate_issuer: str | None = None
    certificate_checked_at: datetime | None = None
    certificate_error: str | None = None
    reviewed_at: datetime | None = None
    review_note: str | None = Field(None, description="Why the platform rejected the domain (or its approval note)")


class DomainRequest(DomainOut):
    tenant_id: UUID
    tenant_code: str
    tenant_name: str
    tenant_status: str
    logo_url: str | None
    display_name: str
    requested_by: str | None = Field(None, description="Email of the agency user who asked for it")


class DomainReview(BaseModel):
    note: str | None = Field(None, max_length=500, description="Required when rejecting; shown to the agency")


# ------------------------------------------------------------ suppliers --
class BrandSupplierOut(BaseModel):
    provider_id: UUID
    code: str
    name: str
    product: str
    enabled: bool = Field(description="Used for this storefront")
    priority: int = Field(description="Lower is tried first")
    locked: bool = Field(description="Set by the platform; the brand cannot change it")
    customised: bool = Field(description="The brand (or platform) has a setting for this storefront")


class BrandSupplierIn(BaseModel):
    enabled: bool = True
    priority: int | None = Field(None, ge=1, le=1000)
    reset: bool = Field(False, description="Remove the brand's setting and use the platform default")


# ---------------------------------------------------------------- users --
class BrandUserInvite(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    role_code: Literal["tenant_admin", "tenant_staff"]


class BrandUser(BaseModel):
    user_id: UUID
    email: str
    full_name: str | None
    roles: list[str]
    status: Literal["invited", "active", "suspended"]
    last_sign_in_at: datetime | None


# ------------------------------------------------------------ subscription --
class PlanIn(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,39}$")
    name: str = Field(min_length=2, max_length=80)
    description: str | None = Field(None, max_length=500)
    currency: str = Field(pattern=CURRENCY)
    monthly_fee: Decimal = Field(ge=0, le=100000, decimal_places=2)
    included_bookings: int = Field(0, ge=0, le=1000000)
    booking_fee: Decimal = Field(Decimal(0), ge=0, le=1000, decimal_places=2)
    sales_percent: Decimal = Field(Decimal(0), ge=0, le=20, decimal_places=2)
    max_custom_domains: int = Field(3, ge=0, le=50)


class PlanUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=80)
    description: str | None = Field(None, max_length=500)
    is_active: bool | None = None


class PlanOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("monthly_fee", "booking_fee")
    id: UUID
    code: str
    name: str
    description: str | None
    currency: str
    monthly_fee: Decimal
    included_bookings: int
    booking_fee: Decimal
    sales_percent: Decimal
    max_custom_domains: int
    is_active: bool
    subscribers: int


class SubscriptionOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("monthly_fee", "booking_fee")
    id: UUID
    plan_code: str
    plan_name: str
    currency: str
    monthly_fee: Decimal
    included_bookings: int
    booking_fee: Decimal
    sales_percent: Decimal
    max_custom_domains: int
    starts_on: date
    trial_ends_on: date | None
    ends_on: date | None
    in_trial: bool


class SubscriptionChange(BaseModel):
    plan_code: str = Field(min_length=2, max_length=40)
    trial_days: int = Field(0, ge=0, le=90, description="Free days from today")


class BillOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("subscription_fee", "booking_fees", "sales_volume", "sales_fees",
                                               "total")
    id: UUID
    bill_number: str
    tenant_id: UUID
    tenant_name: str
    period_from: date
    period_to: date
    issue_date: date
    due_date: date
    currency: str
    subscription_fee: Decimal
    bookings: int
    billable_bookings: int
    booking_fees: Decimal
    sales_volume: Decimal
    sales_fees: Decimal
    total: Decimal
    details: dict
    status: Literal["open", "paid", "overdue"]
    paid_at: datetime | None
    paid_reference: str | None


class BillRunIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM; must have ended")
    tenant_id: UUID | None = None


class BillPaid(BaseModel):
    reference: str = Field(min_length=2, max_length=100)


# ---------------------------------------------------------------- tenants --
class TenantCreate(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,30}$", description="Also the platform subdomain")
    name: str = Field(min_length=2, max_length=80)
    legal_name: str = Field(min_length=2, max_length=200)
    contact_email: EmailStr
    default_currency: str = Field(pattern=CURRENCY)
    plan_code: str = Field(min_length=2, max_length=40)
    trial_days: int = Field(30, ge=0, le=90)
    admin_email: EmailStr
    admin_name: str = Field(min_length=2, max_length=120)
    theme_ids: list[UUID] | None = Field(None, description="Themes the agency may use; leave out for every active "
                                                           "theme")


class TenantUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=80)
    legal_name: str | None = Field(None, min_length=2, max_length=200)
    contact_email: EmailStr | None = None


class StatusChange(BaseModel):
    reason: str | None = Field(None, max_length=500)


class TenantSummary(BaseModel):
    id: UUID
    code: str
    name: str
    kind: str
    status: TenantStatus
    default_currency: str
    primary_domain: str | None
    plan_name: str | None
    bookings_30d: int
    created_at: datetime


class TenantDetail(BaseModel):
    id: UUID
    code: str
    name: str
    kind: str
    status: TenantStatus
    status_reason: str | None
    legal_name: str | None
    contact_email: str | None
    activated_at: datetime | None
    created_at: datetime
    branding: PublicBranding
    theme: PublicTheme | None = None
    settings: BrandSettings
    domains: list[DomainOut]
    crm_url: str | None = Field(None, description="The brand's CRM: its primary website address + /crm")
    subscription: SubscriptionOut | None
    storefront_url: str | None
    go_live_blockers: list[str] = Field(description="Why the brand cannot be activated yet")


# ------------------------------------------------------------------ themes --
class ThemeOut(BaseModel):
    id: UUID
    code: str
    name: str
    description: str | None
    layout: ThemeLayout
    style: ThemeStyle
    builtin: bool
    based_on: UUID | None
    status: Literal["active", "retired"]
    agencies_allowed: int = Field(0, description="Brands that may use this theme")
    agencies_using: int = Field(0, description="Brands whose website uses it now")


class ThemeStylePatch(BaseModel):
    primary: str | None = Field(None, pattern=HEX)
    accent: str | None = Field(None, pattern=HEX)
    font: ThemeFont | None = None
    radius: ThemeRadius | None = None
    surface: ThemeSurface | None = None
    header: ThemeHeader | None = None


class ThemeCopyIn(BaseModel):
    """A new theme made from an existing one: same layout, with its own name and style changes."""

    from_theme_id: UUID
    code: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,39}$")
    name: str = Field(min_length=2, max_length=60)
    description: str | None = Field(None, max_length=300)
    style: ThemeStylePatch = Field(default_factory=ThemeStylePatch)
    grant_all: bool = Field(False, description="Let every brand that may use the original use the copy too")


class ThemeUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=60)
    description: str | None = Field(None, max_length=300)
    status: Literal["active", "retired"] | None = None
    style: ThemeStylePatch | None = Field(None, description="Only for copies; built-in styles are fixed")


class TenantThemesIn(BaseModel):
    theme_ids: list[UUID] = Field(min_length=1, description="Themes this brand may use")


class TenantThemes(BaseModel):
    theme_ids: list[UUID]
    current_theme_id: UUID | None


class BrandThemes(BaseModel):
    current: ThemeOut | None
    available: list[ThemeOut] = Field(description="Active themes this brand may switch to")


class ThemeChoice(BaseModel):
    theme_id: UUID
    use_theme_colours: bool = Field(False, description="Also replace the brand colours with the theme's colours")


# ----------------------------------------------------------- agency earnings --
class AgencyEarningLine(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("markup_amount", "fees_amount", "amount")
    id: UUID
    booking_id: UUID
    booking_reference: str
    kind: Literal["earning", "reversal"] = Field(description="earning when ticketed; reversal when refunded")
    currency: str
    markup_amount: Decimal
    fees_amount: Decimal
    amount: Decimal
    refund_share: Decimal | None
    created_at: datetime
    payout_id: UUID | None
    payout_number: str | None


class AgencyBalance(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("owed", "open_bills", "net_payable")
    tenant_id: UUID
    tenant_name: str
    currency: str
    owed: Decimal = Field(description="Earnings not yet paid out, after refunds")
    open_bills: Decimal = Field(description="Open subscription bills in this currency, deducted at payout")
    net_payable: Decimal = Field(description="What the next payout would send: owed less the bills that fit")
    unpaid_lines: int


class AgencyEarningsPeriod(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("earned", "reversed", "net", "bills", "paid_out")
    currency: str
    bookings: int
    earned: Decimal
    reversed: Decimal
    net: Decimal
    bills: Decimal = Field(description="Subscription bills issued in the period")
    paid_out: Decimal = Field(description="Sent to the agency's bank in the period")


class AgencyStatement(BaseModel):
    period_from: date
    period_to: date
    balances: list[AgencyBalance]
    period: list[AgencyEarningsPeriod]
    lines: list[AgencyEarningLine]


class AgencyPayoutIn(BaseModel):
    currency: str = Field(min_length=3, max_length=3)
    reference: str = Field(min_length=1, max_length=100, description="The bank transfer reference")
    note: str | None = Field(None, max_length=500)


class AgencyPayoutOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("earnings_amount", "bills_offset", "amount")
    id: UUID
    payout_number: str
    tenant_id: UUID
    tenant_name: str
    currency: str
    earnings_amount: Decimal
    bills_offset: Decimal
    amount: Decimal
    bill_numbers: list[str]
    lines: int
    reference: str
    note: str | None
    created_at: datetime
    created_by_name: str | None


# --------------------------------------------------------------- agent desk --
class DeskCustomerIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: str | None = Field(None, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    phone: str | None = Field(None, max_length=30, pattern=r"^\+?[0-9 ()-]{6,30}$")
    customer_type: Literal["individual", "company"] = "individual"
    notes: str | None = Field(None, max_length=2000)


class DeskCustomerOut(BaseModel):
    id: UUID
    full_name: str
    email: str | None
    phone: str | None
    customer_type: str


class DeskBookingIn(BaseModel):
    offer_id: UUID
    customer_id: UUID
    expected_total: Decimal = Field(description="Total agreed with the customer; a different current price is refused")
    passengers: list[PassengerIn | SavedTravellerRef] = Field(min_length=1, max_length=9)
    contact: ContactIn | None = Field(None, description="Defaults to the customer's email and phone")
    save_travellers: bool = Field(False, description="Save newly entered passengers to the customer's profile")


class DeskProductBookingIn(BaseModel):
    """A hotel, car or cruise booked by agency staff for one of the agency's customers."""

    offer_id: UUID
    customer_id: UUID
    expected_total: Decimal = Field(description="Total agreed with the customer; a different current price is refused")
    guests: list[PassengerIn | SavedTravellerRef] = Field(min_length=1, max_length=17,
                                                         description="Everyone staying, driving or sailing")
    contact: ContactIn | None = Field(None, description="Defaults to the customer's email and phone")
    save_travellers: bool = Field(False, description="Save newly entered guests to the customer's profile")


class PaymentLinkIn(BaseModel):
    email: bool = Field(True, description="Email the link to the booking's contact address")


class PaymentLinkOut(BaseModel):
    url: str
    expires_at: datetime = Field(description="When the airline's offer, and so the link, runs out")
    emailed_to: str | None


class PayByLinkIn(BaseModel):
    payment_token: str = Field(min_length=4, max_length=200,
                               description="PSP token from the browser SDK (mock: tok_visa, tok_decline)")
