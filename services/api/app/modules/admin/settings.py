"""Platform settings (permission platform.settings_manage).

- The main storefront: the platform tenant's name, locale, default and selling currencies, products and customer
  sign-up. The same rules as a white-label brand apply: every selling currency needs exchange rates.
- Exchange rates used by pricing to convert supplier fares and rule amounts. Rates are append-only: setting a rate
  adds a row valid from now, so earlier prices stay explainable.
- The deployment configuration, read-only (it comes from environment variables). Secret values are never returned,
  only whether they are set and whether a development default is still in use.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.core import audit
from app.core.auth import CurrentPrincipal
from app.core.config import DEV_MARKETING_LINK_SECRET, DEV_PII_KEY, get_settings
from app.core.db import UnitOfWork, Uow
from app.core.errors import Unprocessable
from app.core.permissions import require_permission
from app.modules.pricing import fx_feed
from app.modules.pricing.fx_feed import FxRefreshResult
from app.modules.whitelabel import brands
from app.modules.whitelabel.schemas import SettingsIn

router = APIRouter(prefix="/v1/admin/settings", tags=["admin"])

PLATFORM_TENANT = UUID("00000000-0000-0000-0000-000000000001")
CURRENCY = r"^[A-Z]{3}$"


class StorefrontDomain(BaseModel):
    domain: str
    is_primary: bool
    status: str


class PlatformSettings(BaseModel):
    name: str
    default_locale: str
    default_currency: str
    currencies: list[str]
    products: list[str]
    customer_signup: bool
    domains: list[StorefrontDomain]
    updated_at: datetime | None
    updated_by_name: str | None


class PlatformSettingsIn(SettingsIn):
    name: str = Field(min_length=2, max_length=80)
    default_locale: str = Field(pattern=r"^[a-z]{2}(-[A-Z]{2})?$")


class FxRate(BaseModel):
    base: str
    quote: str
    rate: Decimal
    source: str
    valid_from: datetime
    previous_rate: Decimal | None
    used_by_storefront: bool = Field(description="The pair converts into a currency a storefront sells in")


class FxRateIn(BaseModel):
    base: str = Field(pattern=CURRENCY)
    quote: str = Field(pattern=CURRENCY)
    rate: Decimal = Field(gt=0, le=Decimal("1000000"), max_digits=20, decimal_places=10)
    set_inverse: bool = Field(True, description="Also set quote→base to 1/rate")


class ConfigItem(BaseModel):
    key: str
    label: str
    value: str
    warning: str | None = None


class SystemConfig(BaseModel):
    environment: str
    items: list[ConfigItem]


class SettingsOut(BaseModel):
    platform: PlatformSettings
    fx_rates: list[FxRate]
    system: SystemConfig


async def _platform(uow: UnitOfWork) -> PlatformSettings:
    s = await brands.get_settings_row(uow, PLATFORM_TENANT)
    async with uow.system():
        t = (await uow.execute(
            """select t.name, t.default_locale, st.updated_at, u.full_name as updated_by_name
               from public.tenants t join public.tenant_settings st on st.tenant_id = t.id
               left join public.user_profiles u on u.id = st.updated_by where t.id = :t""",
            {"t": PLATFORM_TENANT})).one()
        domains = (await uow.execute(
            """select domain::text as domain, is_primary, status from public.tenant_domains where tenant_id = :t
               order by is_primary desc, domain""", {"t": PLATFORM_TENANT})).all()
    return PlatformSettings(name=t.name, default_locale=t.default_locale, **s.model_dump(),
                            domains=[StorefrontDomain(**d._mapping) for d in domains],
                            updated_at=t.updated_at, updated_by_name=t.updated_by_name)


async def _fx(uow: UnitOfWork) -> list[FxRate]:
    async with uow.system():
        rows = (await uow.execute(
            """with ranked as (
                 select base, quote, rate, source, valid_from,
                        lead(rate) over (partition by base, quote order by valid_from desc) as previous_rate,
                        row_number() over (partition by base, quote order by valid_from desc) as n
                 from public.fx_rates where valid_from <= now())
               select r.base, r.quote, r.rate, r.source, r.valid_from, r.previous_rate,
                      exists (select 1 from public.tenant_settings s join public.tenants t on t.id = s.tenant_id
                              where t.status = 'active' and r.quote = any(s.currencies)) as used_by_storefront
               from ranked r where n = 1 order by r.base, r.quote""")).all()
    return [FxRate(base=r.base.strip(), quote=r.quote.strip(), rate=r.rate, source=r.source,
                   valid_from=r.valid_from, previous_rate=r.previous_rate,
                   used_by_storefront=r.used_by_storefront) for r in rows]


def _system() -> SystemConfig:
    s = get_settings()
    prod = s.environment == "production"

    def on(v: bool) -> str:
        return "On" if v else "Off"

    items = [
        ConfigItem(key="require_mfa_for_staff", label="Two-factor required for staff",
                   value=on(s.require_mfa_for_staff),
                   warning=None if s.require_mfa_for_staff or not prod else "Staff can sign in without 2FA"),
        ConfigItem(key="payment_gateway", label="Payment gateway", value=s.payment_gateway,
                   warning="Payments are simulated" if s.payment_gateway == "mock" and prod else None),
        ConfigItem(key="jobs_mode", label="Background jobs", value=s.jobs_mode),
        ConfigItem(key="smtp", label="Outgoing email",
                   value=f"{s.smtp_host}:{s.smtp_port} as {s.mail_from}" if s.smtp_enabled else "Off",
                   warning=None if s.smtp_enabled else "Emails are queued but not sent"),
        ConfigItem(key="domain_verification", label="Brand domain verification", value=s.domain_verification,
                   warning="Domains are accepted without a DNS check" if s.domain_verification == "mock" and prod
                   else None),
        ConfigItem(key="document_scanner", label="Malware scanning of uploads",
                   value=f"ClamAV at {s.clamd_host}:{s.clamd_port}" if s.document_scanner == "clamd"
                   else s.document_scanner,
                   warning=None if s.document_scanner == "clamd" or not prod
                   else "Uploaded partner documents are not checked for malware"),
        ConfigItem(key="fx_feed", label="Exchange-rate feed",
                   value=f"ECB daily reference rates (held back above {s.fx_feed_max_change_pct:g}% moves)"
                   if s.fx_feed == "ecb" else "Off - rates are set by hand",
                   warning=None if s.fx_feed == "ecb" or not prod else "Exchange rates only change when set by hand"),
        ConfigItem(key="console_url", label="Console URL", value=s.console_url),
        ConfigItem(key="storefront_url", label="Storefront URL", value=s.storefront_url),
        ConfigItem(key="white_label_base_domain", label="Brand sub-domain base", value=s.white_label_base_domain),
        ConfigItem(key="offer_ttl_seconds", label="Search offers valid for", value=f"{s.offer_ttl_seconds // 60} min"),
        ConfigItem(key="partner_application_rate_limit", label="Partner applications per hour (per IP)",
                   value=str(s.partner_application_rate_limit)),
        ConfigItem(key="marketing_clicks_per_minute", label="Tracked marketing clicks per minute (per IP)",
                   value=str(s.marketing_clicks_per_minute)),
        ConfigItem(key="supabase_secret_key", label="Supabase secret key",
                   value="Set" if s.supabase_secret_key else "Not set",
                   warning=None if s.supabase_secret_key else "Invitations and file uploads will fail"),
        ConfigItem(key="pii_encryption_key", label="Personal-data encryption key",
                   value="Development key" if s.pii_encryption_key.get_secret_value() == DEV_PII_KEY else "Set",
                   warning="Replace before storing real passenger data"
                   if s.pii_encryption_key.get_secret_value() == DEV_PII_KEY else None),
        ConfigItem(key="marketing_link_secret", label="Marketing link signing secret",
                   value="Development secret"
                   if s.marketing_link_secret.get_secret_value() == DEV_MARKETING_LINK_SECRET else "Set",
                   warning="Replace so click links cannot be forged"
                   if s.marketing_link_secret.get_secret_value() == DEV_MARKETING_LINK_SECRET else None),
    ]
    return SystemConfig(environment=s.environment, items=items)


async def _out(uow: UnitOfWork) -> SettingsOut:
    return SettingsOut(platform=await _platform(uow), fx_rates=await _fx(uow), system=_system())


@router.get("", response_model=SettingsOut, summary="Platform settings, exchange rates and deployment configuration")
async def get_platform_settings(principal: CurrentPrincipal, uow: Uow) -> SettingsOut:
    await require_permission(uow, "platform.settings_manage")
    return await _out(uow)


@router.put("/platform", response_model=SettingsOut, summary="Update the main storefront's settings")
async def update_platform(body: PlatformSettingsIn, principal: CurrentPrincipal, uow: Uow) -> SettingsOut:
    await require_permission(uow, "platform.settings_manage")
    async with uow.system():
        before = (await uow.execute("select name, default_locale from public.tenants where id = :t",
                                    {"t": PLATFORM_TENANT})).one()
    # Currencies, products and sign-up follow the brand rules (including the exchange-rate check).
    await brands.update_settings(uow, PLATFORM_TENANT, body)
    if (before.name, before.default_locale) != (body.name, body.default_locale):
        async with uow.system():
            await uow.execute("update public.tenants set name = :n, default_locale = :l where id = :t",
                              {"n": body.name, "l": body.default_locale, "t": PLATFORM_TENANT})
        await audit.record(uow, action="platform.settings_updated", resource_type="tenant",
                           resource_id=PLATFORM_TENANT, tenant_id=PLATFORM_TENANT,
                           before={"name": before.name, "default_locale": before.default_locale},
                           after={"name": body.name, "default_locale": body.default_locale})
    return await _out(uow)


@router.post("/fx-rates/refresh", response_model=FxRefreshResult,
             summary="Pull the latest ECB reference rates now")
async def refresh_fx_rates(principal: CurrentPrincipal, uow: Uow) -> FxRefreshResult:
    await require_permission(uow, "platform.settings_manage")
    return await fx_feed.refresh(uow)


@router.put("/fx-rates", response_model=SettingsOut, summary="Set an exchange rate from now on")
async def set_fx_rate(body: FxRateIn, principal: CurrentPrincipal, uow: Uow) -> SettingsOut:
    await require_permission(uow, "platform.settings_manage")
    if body.base == body.quote:
        raise Unprocessable("Choose two different currencies")
    pairs: list[tuple[str, str, Decimal]] = [(body.base, body.quote, body.rate)]
    if body.set_inverse:
        pairs.append((body.quote, body.base, (Decimal(1) / body.rate).quantize(Decimal("0.0000000001"))))
    async with uow.system():
        for base, quote, rate in pairs:
            await uow.execute(
                """insert into public.fx_rates (base, quote, rate, source, valid_from)
                   values (:b, :q, :r, 'manual', now())""", {"b": base, "q": quote, "r": rate})
    await audit.record(uow, action="fx_rate.set", resource_type="fx_rate", resource_id=f"{body.base}{body.quote}",
                       tenant_id=PLATFORM_TENANT,
                       after={f"{b}->{q}": str(r) for b, q, r in pairs})
    return await _out(uow)

