"""Brand set-up shared by brand administrators and platform staff: branding, logo, settings, public resolve."""

from typing import Any
from urllib.parse import quote, urlsplit
from uuid import UUID, uuid4

from app.core import audit
from app.core.config import get_settings
from app.core.db import UnitOfWork
from app.core.errors import Forbidden, NotFound, Unauthenticated, Unprocessable
from app.core.permissions import enforce_staff_mfa
from app.core.supabase_admin import storage_delete, storage_upload
from app.modules.whitelabel import domains, themes
from app.modules.whitelabel.schemas import (
    BrandingIn,
    BrandSettings,
    CrmSite,
    PublicBranding,
    PublicTenant,
    SettingsIn,
    TenantDetail,
)

BUCKET = "branding"
MAX_LOGO_BYTES = 1024 * 1024
_IMAGES: tuple[tuple[bytes, str, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
)


# ------------------------------------------------------------------- access --
async def require_brand(uow: UnitOfWork, tenant_id: UUID, permission: str = "whitelabel.manage", *,
                        staff_permission: str = "tenants.manage") -> Any:
    """The caller holds `permission` for this brand (or platform-wide), or `staff_permission` platform-wide.
    Returns the tenant row."""
    if uow.principal is None:
        raise Unauthenticated()
    enforce_staff_mfa(uow)
    if not (await uow.has_permission(permission, "tenant", tenant_id)
            or await uow.has_permission(staff_permission, "platform", None)):
        raise Forbidden(f"Missing permission '{permission}'")
    async with uow.system():
        row = (await uow.execute("select * from public.tenants where id = :id", {"id": tenant_id})).first()
    if row is None:
        raise NotFound("Brand not found")
    return row


# ------------------------------------------------------------------- public --
def logo_url(path: str | None) -> str | None:
    if not path:
        return None
    return f"{get_settings().supabase_url.rstrip('/')}/storage/v1/object/public/{BUCKET}/{quote(path)}"


def _branding(r: Any) -> PublicBranding:
    return PublicBranding(
        display_name=r.display_name, tagline=r.tagline, logo_url=logo_url(r.logo_path),
        primary_color=r.primary_color, accent_color=r.accent_color, font=r.font, hero_heading=r.hero_heading,
        hero_text=r.hero_text, footer_text=r.footer_text,
        support_email=str(r.support_email) if r.support_email else None, support_phone=r.support_phone,
        terms_url=r.terms_url, privacy_url=r.privacy_url)


BRAND_SQL = """
    select t.id, t.code, t.name, t.kind::text as kind, t.status::text as status, t.default_currency,
           t.default_locale, s.currencies, s.products, s.customer_signup, s.allowed_products, b.*,
           th.code as theme_code, th.name as theme_name, th.layout as theme_layout, th.style as theme_style
    from public.tenants t
    join public.tenant_branding b on b.tenant_id = t.id
    join public.tenant_settings s on s.tenant_id = t.id
    left join public.storefront_themes th on th.id = b.theme_id
"""


def _public(r: Any) -> PublicTenant:
    return PublicTenant(id=r.id, code=r.code, name=r.name, kind=r.kind, default_currency=r.default_currency.strip(),
                        default_locale=r.default_locale, currencies=list(r.currencies), products=list(r.products),
                        customer_signup=r.customer_signup, branding=_branding(r),
                        theme=themes.public(r.theme_code, r.theme_name, r.theme_layout, r.theme_style))


async def resolve(uow: UnitOfWork, host: str, preview_theme: str | None = None) -> PublicTenant:
    hostname = host.split(":", 1)[0].strip().lower().rstrip(".")
    async with uow.system():
        row = (await uow.execute(
            BRAND_SQL + """ join public.tenant_domains d on d.tenant_id = t.id
                            where d.domain = :host and d.status = 'verified' and t.status = 'active'""",
            {"host": hostname})).first()
    if row is None:
        raise NotFound("No active storefront for this host")
    out = _public(row)
    if preview_theme and preview_theme != (out.theme.code if out.theme else None):
        theme = await themes.preview(uow, row.id, preview_theme)
        if theme is not None:
            out.theme, out.previewing = theme, True
    return out


def storefront_url(domain: str | None) -> str | None:
    if not domain:
        return None
    base = urlsplit(get_settings().storefront_url)
    port = f":{base.port}" if base.port else ""
    return f"{base.scheme}://{domain}{port}"


CRM_PATH = "/crm"


def crm_url(domain: str | None) -> str | None:
    """The CRM sits under /crm on the brand's own website address."""
    url = storefront_url(domain)
    return f"{url}{CRM_PATH}" if url else None


async def tenant_crm_url(uow: UnitOfWork, tenant_id: UUID) -> str:
    """The brand's CRM address (on its primary domain) for links in emails; the platform's otherwise."""
    async with uow.system():
        domain = (await uow.execute(
            """select domain::text from public.tenant_domains
               where tenant_id = :t and is_primary and status = 'verified'""",
            {"t": tenant_id})).scalar()
    return crm_url(domain) or get_settings().console_url.rstrip("/")


async def resolve_crm(uow: UnitOfWork, host: str) -> CrmSite:
    """The brand whose CRM answers at `host` (any verified domain, live or not)."""
    hostname = host.split(":", 1)[0].strip().lower().rstrip(".")
    async with uow.system():
        row = (await uow.execute(
            BRAND_SQL + """ join public.tenant_domains d on d.tenant_id = t.id
                            where d.domain = :host and d.status = 'verified'""",
            {"host": hostname})).first()
    if row is None:
        raise NotFound("No CRM at this address")
    return CrmSite(id=row.id, code=row.code, name=row.name, kind=row.kind, status=row.status,
                   display_name=row.display_name, logo_url=logo_url(row.logo_path), primary_color=row.primary_color)


# --------------------------------------------------------------- branding --
async def update_branding(uow: UnitOfWork, tenant_id: UUID, body: BrandingIn) -> PublicBranding:
    assert uow.principal is not None
    values = body.model_dump()
    async with uow.system():
        before = (await uow.execute("select * from public.tenant_branding where tenant_id = :t",
                                    {"t": tenant_id})).first()
        sets = ", ".join(f"{k} = :{k}" for k in values)
        row = (await uow.execute(
            f"update public.tenant_branding set {sets}, updated_by = :by where tenant_id = :t returning *",
            {**values, "support_email": str(body.support_email) if body.support_email else None,
             "t": tenant_id, "by": uow.principal.user_id})).first()
    if row is None:
        raise NotFound("Brand not found")
    changed = {k: v for k, v in values.items() if str(getattr(before, k) or "") != str(v or "")}
    await audit.record(uow, action="tenant.branding_updated", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, after={k: str(v) if v is not None else None for k, v in changed.items()})
    return _branding(row)


def sniff_image(data: bytes) -> tuple[str, str]:
    for signature, content_type, ext in _IMAGES:
        if data.startswith(signature):
            return content_type, ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    raise Unprocessable("Upload a PNG, JPEG or WebP image", extra={"code": "unsupported_image"})


async def set_logo(uow: UnitOfWork, tenant_id: UUID, data: bytes) -> PublicBranding:
    assert uow.principal is not None
    if not data:
        raise Unprocessable("The file is empty")
    if len(data) > MAX_LOGO_BYTES:
        raise Unprocessable("Logos can be at most 1 MB", extra={"code": "file_too_large"})
    content_type, ext = sniff_image(data)
    path = f"{tenant_id}/logo-{uuid4().hex[:12]}.{ext}"
    await storage_upload(BUCKET, path, data, content_type)
    async with uow.system():
        old = (await uow.execute(
            """update public.tenant_branding b set logo_path = :p, updated_by = :by
               from public.tenant_branding o where b.tenant_id = :t and o.tenant_id = b.tenant_id
               returning o.logo_path as old_path, b.*""",
            {"p": path, "t": tenant_id, "by": uow.principal.user_id})).first()
    if old is None:
        raise NotFound("Brand not found")
    if old.old_path:
        await storage_delete(BUCKET, old.old_path)
    await audit.record(uow, action="tenant.logo_updated", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, after={"logo_path": path})
    return _branding(old)


async def remove_logo(uow: UnitOfWork, tenant_id: UUID) -> PublicBranding:
    async with uow.system():
        old = (await uow.execute(
            """update public.tenant_branding b set logo_path = null
               from public.tenant_branding o where b.tenant_id = :t and o.tenant_id = b.tenant_id
               returning o.logo_path as old_path, b.*""", {"t": tenant_id})).first()
    if old is None:
        raise NotFound("Brand not found")
    if old.old_path:
        await storage_delete(BUCKET, old.old_path)
        await audit.record(uow, action="tenant.logo_removed", resource_type="tenant", resource_id=tenant_id,
                           tenant_id=tenant_id)
    return _branding(old)


# --------------------------------------------------------------- settings --
async def get_settings_row(uow: UnitOfWork, tenant_id: UUID) -> BrandSettings:
    async with uow.system():
        r = (await uow.execute(
            """select t.default_currency, s.currencies, s.products, s.customer_signup, s.allowed_products
               from public.tenants t
               join public.tenant_settings s on s.tenant_id = t.id where t.id = :t""", {"t": tenant_id})).first()
    if r is None:
        raise NotFound("Brand not found")
    return BrandSettings(default_currency=r.default_currency.strip(), currencies=list(r.currencies),
                         products=list(r.products), customer_signup=r.customer_signup,
                         allowed_products=list(r.allowed_products))


async def update_settings(uow: UnitOfWork, tenant_id: UUID, body: SettingsIn) -> BrandSettings:
    assert uow.principal is not None
    currencies = body.currencies if body.default_currency in body.currencies else [body.default_currency,
                                                                                   *body.currencies]
    async with uow.system():
        # Prices are converted from the brand's rule currencies and its default currency into each selling
        # currency, so every pair needs an exchange rate.
        sources = {body.default_currency} | {r.currency.strip() for r in (await uow.execute(
            """select distinct currency from public.pricing_rules where tenant_id = :t and is_active
                 and (effective_to is null or effective_to > now())""", {"t": tenant_id})).all()}
        rates = {(r.base.strip(), r.quote.strip()) for r in (await uow.execute(
            "select distinct base, quote from public.fx_rates")).all()}
        missing = sorted(f"{s}->{c}" for c in currencies for s in sources if s != c and (s, c) not in rates)
        if missing:
            raise Unprocessable(f"No exchange rate for {', '.join(missing)}", extra={"code": "fx_missing"})
        before = await get_settings_row(uow, tenant_id)
        not_allowed = [p for p in body.products if p not in before.allowed_products]
        if not_allowed:
            raise Unprocessable(f"Not included for your brand: {', '.join(not_allowed)}. "
                                "Contact the platform to add it.",
                                extra={"code": "product_not_allowed", "allowed": before.allowed_products})
        await uow.execute("update public.tenants set default_currency = :c where id = :t",
                          {"c": body.default_currency, "t": tenant_id})
        await uow.execute(
            """update public.tenant_settings set currencies = :cur, products = :p, customer_signup = :s,
                      updated_by = :by where tenant_id = :t""",
            {"cur": currencies, "p": list(dict.fromkeys(body.products)), "s": body.customer_signup, "t": tenant_id,
             "by": uow.principal.user_id})
    after = await get_settings_row(uow, tenant_id)
    await audit.record(uow, action="tenant.settings_updated", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, before=before.model_dump(), after=after.model_dump())
    return after


# ----------------------------------------------------------------- detail --
async def detail(uow: UnitOfWork, tenant_id: UUID) -> TenantDetail:
    from app.modules.whitelabel import billing  # billing imports brands for access checks

    async with uow.system():
        r = (await uow.execute(
            BRAND_SQL.replace("select t.id,", "select t.status_reason, t.legal_name, t.contact_email, "
                                                "t.activated_at, t.created_at as tenant_created_at, t.id,")
            + " where t.id = :t", {"t": tenant_id})).first()
    if r is None:
        raise NotFound("Brand not found")
    doms = await domains.list_domains(uow, tenant_id)
    sub = await billing.current_subscription(uow, tenant_id)
    primary = next((d.domain for d in doms if d.is_primary), None)
    blockers = []
    if r.kind == "white_label":
        if sub is None:
            blockers.append("No subscription plan")
        if not any(d.status == "verified" for d in doms):
            blockers.append("No verified domain")
    return TenantDetail(
        id=r.id, code=r.code, name=r.name, kind=r.kind, status=r.status, status_reason=r.status_reason,
        legal_name=r.legal_name, contact_email=str(r.contact_email) if r.contact_email else None,
        activated_at=r.activated_at, created_at=r.tenant_created_at, branding=_branding(r),
        theme=themes.public(r.theme_code, r.theme_name, r.theme_layout, r.theme_style),
        settings=BrandSettings(default_currency=r.default_currency.strip(), currencies=list(r.currencies),
                               products=list(r.products), customer_signup=r.customer_signup,
                               allowed_products=list(r.allowed_products)),
        domains=doms, subscription=sub, storefront_url=storefront_url(primary), crm_url=crm_url(primary),
        go_live_blockers=blockers)
