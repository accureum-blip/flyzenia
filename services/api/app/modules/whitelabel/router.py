"""White-label API (blueprint §4.5, P7 'white-label'): public resolve, brand set-up, staff onboarding and billing.

Brand routes (`/v1/tenants/{tenant_id}/...`) serve the brand's own administrators (permissions at that tenant's
scope) and platform staff (`tenants.read` / `tenants.manage`), so both use the same screens.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, File, Header, Path, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response

from app.core import ratelimit
from app.core.auth import CurrentPrincipal
from app.core.context import get_request_info
from app.core.csvout import Format, csv_response
from app.core.db import UnitOfWork, Uow
from app.core.errors import Unprocessable
from app.core.idempotency import run_idempotent
from app.core.permissions import enforce_staff_mfa, require_permission
from app.modules.bookings.schemas import BookingOut
from app.modules.finance import reports
from app.modules.finance.schemas import SalesRow
from app.modules.pricing import profiles
from app.modules.pricing.schemas import RuleIn, RuleOut
from app.modules.products.schemas import ProductName
from app.modules.whitelabel import access, billing, brands, desk, domains, earnings, suppliers, tenants, themes, users
from app.modules.whitelabel.schemas import (
    AgencyBalance,
    AgencyEarningLine,
    AgencyPayoutIn,
    AgencyPayoutOut,
    AgencyStatement,
    AgencySupplierIn,
    AgencySupplierOut,
    AllowedProductsIn,
    BillOut,
    BillPaid,
    BillRunIn,
    BrandingIn,
    BrandSettings,
    BrandSupplierIn,
    BrandSupplierOut,
    BrandThemes,
    BrandUser,
    BrandUserInvite,
    CrmSite,
    DeskBookingIn,
    DeskCustomerIn,
    DeskCustomerOut,
    DeskProductBookingIn,
    DomainIn,
    DomainOut,
    DomainRequest,
    DomainReview,
    PayByLinkIn,
    PaymentLinkIn,
    PaymentLinkOut,
    PlanIn,
    PlanOut,
    PlanUpdate,
    PublicBranding,
    PublicTenant,
    SettingsIn,
    StatusChange,
    SubscriptionChange,
    SubscriptionOut,
    TenantCreate,
    TenantDetail,
    TenantSummary,
    TenantThemes,
    TenantThemesIn,
    TenantUpdate,
    ThemeChoice,
    ThemeCopyIn,
    ThemeOut,
    ThemeUpdate,
)

public_router = APIRouter(prefix="/v1", tags=["tenants"])
brand_router = APIRouter(prefix="/v1/tenants/{tenant_id}", tags=["brand"])
admin_router = APIRouter(prefix="/v1/admin", tags=["tenants"])
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=255)]


class BrandRuleIn(RuleIn):
    kind: Literal["markup", "service_fee"]


# =================================================================== public ==
@public_router.get("/tenants/resolve", response_model=PublicTenant,
                   summary="Resolve a storefront host to its brand, theme and settings (public)")
async def resolve_tenant(uow: Uow, host: str = Query(min_length=1, max_length=253),
                         preview_theme: str | None = Query(None, max_length=40,
                                                           description="Show the site in another theme the brand "
                                                                       "may use")) -> PublicTenant:
    return await brands.resolve(uow, host, preview_theme)


@public_router.get("/tenants/resolve-crm", response_model=CrmSite,
                   summary="Which brand's CRM answers at this website address (public; for the CRM sign-in page)")
async def resolve_crm(uow: Uow, host: str = Query(min_length=1, max_length=253)) -> CrmSite:
    return await brands.resolve_crm(uow, host)


@public_router.get("/edge/tls-allowed", summary="Edge on-demand TLS check: 200 only for live verified domains",
                   responses={404: {"description": "Do not issue a certificate"}})
async def tls_allowed(uow: Uow, domain: str = Query(min_length=1, max_length=253)) -> Response:
    if await domains.tls_allowed(uow, domain):
        return Response(status_code=200)
    return Response(status_code=404)


# ==================================================================== brand ==
async def _custom_domain_limit(uow: UnitOfWork, tenant_id: UUID) -> int | None:
    sub = await billing.current_subscription(uow, tenant_id)
    if sub is None:
        async with uow.system():
            kind = (await uow.execute("select kind::text from public.tenants where id = :t", {"t": tenant_id})).scalar()
        return None if kind == "platform" else 0
    return sub.max_custom_domains


@brand_router.get("", response_model=TenantDetail, summary="Brand overview: theme, settings, domains, plan")
async def get_brand(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow) -> TenantDetail:
    await brands.require_brand(uow, tenant_id, staff_permission="tenants.read")
    return await brands.detail(uow, tenant_id)


@brand_router.get("/themes", response_model=BrandThemes, summary="Website themes this brand may use")
async def brand_themes(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow) -> BrandThemes:
    await brands.require_brand(uow, tenant_id, staff_permission="tenants.read")
    return await themes.brand_themes(uow, tenant_id)


@brand_router.put("/theme", response_model=BrandThemes,
                  summary="Switch the website theme (logo, colours and text stay unless use_theme_colours)")
async def choose_theme(tenant_id: UUID, body: ThemeChoice, principal: CurrentPrincipal, uow: Uow) -> BrandThemes:
    await brands.require_brand(uow, tenant_id)
    return await themes.choose(uow, tenant_id, body)


@brand_router.put("/branding", response_model=PublicBranding, summary="Update the storefront theme and content")
async def put_branding(tenant_id: UUID, body: BrandingIn, principal: CurrentPrincipal, uow: Uow) -> PublicBranding:
    await brands.require_brand(uow, tenant_id)
    return await brands.update_branding(uow, tenant_id, body)


@brand_router.post("/branding/logo", response_model=PublicBranding,
                   summary="Upload the logo (PNG, JPEG or WebP, up to 1 MB)")
async def upload_logo(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow,
                      file: Annotated[UploadFile, File()]) -> PublicBranding:
    await brands.require_brand(uow, tenant_id)
    return await brands.set_logo(uow, tenant_id, await file.read(brands.MAX_LOGO_BYTES + 1))


@brand_router.delete("/branding/logo", response_model=PublicBranding, summary="Remove the logo")
async def delete_logo(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow) -> PublicBranding:
    await brands.require_brand(uow, tenant_id)
    return await brands.remove_logo(uow, tenant_id)


@brand_router.put("/settings", response_model=BrandSettings, summary="Currencies, products and customer sign-up")
async def put_settings(tenant_id: UUID, body: SettingsIn, principal: CurrentPrincipal, uow: Uow) -> BrandSettings:
    await brands.require_brand(uow, tenant_id)
    return await brands.update_settings(uow, tenant_id, body)


@brand_router.get("/domains", response_model=list[DomainOut], summary="Storefront domains and the DNS records needed")
async def list_domains(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[DomainOut]:
    await brands.require_brand(uow, tenant_id, staff_permission="tenants.read")
    return await domains.list_domains(uow, tenant_id)


@brand_router.post("/domains", status_code=201, response_model=DomainOut,
                   summary="Ask for a custom domain (platform staff approve it; staff adding one approve it at once)")
async def add_domain(tenant_id: UUID, body: DomainIn, principal: CurrentPrincipal, uow: Uow) -> DomainOut:
    await brands.require_brand(uow, tenant_id)
    as_staff = await uow.has_permission("tenants.manage", "platform", None)
    return await domains.add_domain(uow, tenant_id, body.domain, max_custom=await _custom_domain_limit(uow, tenant_id),
                                    approved=as_staff)


@brand_router.post("/domains/{domain_id}/verify", response_model=DomainOut, summary="Check the DNS record now")
async def verify_domain(tenant_id: UUID, domain_id: UUID, principal: CurrentPrincipal, uow: Uow) -> DomainOut:
    await brands.require_brand(uow, tenant_id)
    return await domains.verify_now(uow, tenant_id, domain_id)


@brand_router.post("/domains/{domain_id}/certificate", response_model=DomainOut,
                   summary="Check the domain's HTTPS certificate now")
async def check_certificate(tenant_id: UUID, domain_id: UUID, principal: CurrentPrincipal, uow: Uow) -> DomainOut:
    await brands.require_brand(uow, tenant_id)
    return await domains.check_certificate_now(uow, tenant_id, domain_id)


@brand_router.post("/domains/{domain_id}/primary", response_model=list[DomainOut],
                   summary="Use this verified domain in links and emails")
async def primary_domain(tenant_id: UUID, domain_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[DomainOut]:
    await brands.require_brand(uow, tenant_id)
    return await domains.make_primary(uow, tenant_id, domain_id)


@brand_router.delete("/domains/{domain_id}", response_model=list[DomainOut], summary="Remove a custom domain")
async def remove_domain(tenant_id: UUID, domain_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[DomainOut]:
    await brands.require_brand(uow, tenant_id)
    return await domains.remove_domain(uow, tenant_id, domain_id)


async def _brand_rules(uow: UnitOfWork, tenant_id: UUID) -> list[RuleOut]:
    async with uow.system():
        rows = (await uow.execute(
            f"""select {profiles.RULE_COLUMNS} from public.pricing_rules r
                left join public.user_profiles u on u.id = r.created_by
                where r.tenant_id = :t and r.sales_channel = 'white_label' and r.partner_id is null
                  and r.pricing_profile_id is null
                order by (r.effective_to is null or r.effective_to > now()) desc, r.product, r.kind, r.priority,
                         r.effective_from desc""", {"t": tenant_id})).all()
    return [profiles._rule(r) for r in rows]


@brand_router.get("/pricing-rules", response_model=list[RuleOut], summary="The brand's markup and service fees")
async def list_rules(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[RuleOut]:
    await brands.require_brand(uow, tenant_id, "pricing.read", staff_permission="pricing.read")
    return await _brand_rules(uow, tenant_id)


@brand_router.post("/pricing-rules", status_code=201, response_model=list[RuleOut],
                   summary="Add a markup or service fee (in the brand's default currency)")
async def add_rule(tenant_id: UUID, body: BrandRuleIn, principal: CurrentPrincipal, uow: Uow) -> list[RuleOut]:
    tenant = await brands.require_brand(uow, tenant_id, "pricing.manage", staff_permission="pricing.manage")
    if tenant.kind != "white_label":
        raise Unprocessable("Platform pricing is managed under Pricing")
    allowed = (await brands.get_settings_row(uow, tenant_id)).allowed_products
    if access.PRODUCT_OF[body.product] not in allowed:
        raise Unprocessable("This brand may not sell that product", extra={"code": "product_not_allowed"})
    await profiles._insert_rule(uow, kind=body.kind, body=body, currency=tenant.default_currency.strip(),
                                channel="white_label", tenant_id=tenant_id)
    return await _brand_rules(uow, tenant_id)


@brand_router.delete("/pricing-rules/{rule_id}", response_model=list[RuleOut],
                     summary="Stop a rule from now on (bookings keep their price)")
async def end_rule(tenant_id: UUID, rule_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[RuleOut]:
    await brands.require_brand(uow, tenant_id, "pricing.manage", staff_permission="pricing.manage")
    await profiles.end_rule(uow, rule_id, tenant_id=tenant_id)
    return await _brand_rules(uow, tenant_id)


@brand_router.get("/users", response_model=list[BrandUser], summary="Brand administrators and staff")
async def list_users(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[BrandUser]:
    await brands.require_brand(uow, tenant_id, "users.read", staff_permission="tenants.read")
    return await users.list_users(uow, tenant_id)


@brand_router.post("/users", status_code=201, response_model=BrandUser, summary="Invite a brand user")
async def invite_user(tenant_id: UUID, body: BrandUserInvite, request: Request, principal: CurrentPrincipal,
                      uow: Uow, idempotency_key: IdempotencyKey) -> JSONResponse:
    await brands.require_brand(uow, tenant_id, "users.manage")
    as_staff = await uow.has_permission("tenants.manage", "platform", None)

    async def handler() -> tuple[int, BrandUser]:
        return 201, await users.invite(uow, tenant_id, body, as_staff=as_staff)

    return await run_idempotent(uow, request, scope=f"POST /v1/tenants/{tenant_id}/users", payload=body,
                                handler=handler)


@brand_router.post("/users/{user_id}/suspend", response_model=BrandUser, summary="Suspend a brand user")
async def suspend_user(tenant_id: UUID, user_id: UUID, principal: CurrentPrincipal, uow: Uow) -> BrandUser:
    await brands.require_brand(uow, tenant_id, "users.manage")
    as_staff = await uow.has_permission("tenants.manage", "platform", None)
    return await users.set_status(uow, tenant_id, user_id, active=False, as_staff=as_staff)


@brand_router.post("/users/{user_id}/reactivate", response_model=BrandUser, summary="Reactivate a brand user")
async def reactivate_user(tenant_id: UUID, user_id: UUID, principal: CurrentPrincipal, uow: Uow) -> BrandUser:
    await brands.require_brand(uow, tenant_id, "users.manage")
    as_staff = await uow.has_permission("tenants.manage", "platform", None)
    return await users.set_status(uow, tenant_id, user_id, active=True, as_staff=as_staff)


def _period(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    date_to = date_to or datetime.now(UTC).date()
    date_from = date_from or date_to.replace(day=1)
    if date_from > date_to or date_to - date_from > timedelta(days=366):
        raise Unprocessable("Choose a range of up to one year", extra={"code": "bad_range"})
    return date_from, date_to


@brand_router.get("/reports/sales", response_model=list[SalesRow], summary="The brand's sales (ticketed bookings)")
async def brand_sales(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow,
                      group_by: Literal["route", "day", "month", "product"] = "day",
                      date_from: date | None = Query(None, alias="from"),
                      date_to: date | None = Query(None, alias="to"), format: Format = "json",
                      product: Literal["flight", "hotel", "car", "cruise"] | None = Query(
                          None, description="Only this product")):
    await brands.require_brand(uow, tenant_id, "reports.read", staff_permission="reports.read")
    rows = await reports.sales(uow, group_by, *_period(date_from, date_to), tenant_id=tenant_id, product=product)
    name = f"brand-sales-{product + '-' if product else ''}by-{group_by}.csv"
    return csv_response(rows, name, SalesRow) if format == "csv" else rows


@brand_router.post("/desk/customers", status_code=201, response_model=DeskCustomerOut,
                   summary="Agent desk: add a customer to the agency's customer list")
async def desk_customer(tenant_id: UUID, body: DeskCustomerIn, request: Request, principal: CurrentPrincipal,
                        uow: Uow, idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, DeskCustomerOut]:
        return 201, await desk.create_customer(uow, tenant_id, body)

    return await run_idempotent(uow, request, scope=f"POST /v1/tenants/{tenant_id}/desk/customers", payload=body,
                                handler=handler)


@brand_router.post("/desk/bookings", status_code=201, response_model=BookingOut,
                   summary="Agent desk: book an offer for one of the agency's customers (then send a payment link)")
async def desk_booking(tenant_id: UUID, body: DeskBookingIn, request: Request, principal: CurrentPrincipal,
                       uow: Uow, idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, BookingOut]:
        return 201, await desk.create_booking(uow, request, tenant_id, body)

    return await run_idempotent(uow, request, scope=f"POST /v1/tenants/{tenant_id}/desk/bookings", payload=body,
                                handler=handler)


@brand_router.post("/desk/{product}/bookings", status_code=201, response_model=BookingOut,
                   summary="Agent desk: book a hotel, car or cruise for one of the agency's customers "
                           "(then send a payment link; cruises take the deposit)")
async def desk_product_booking(tenant_id: UUID, product: Annotated[ProductName, Path()], body: DeskProductBookingIn,
                               request: Request, principal: CurrentPrincipal, uow: Uow,
                               idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, BookingOut]:
        return 201, await desk.create_product_booking(uow, request, tenant_id, product, body)

    return await run_idempotent(uow, request, scope=f"POST /v1/tenants/{tenant_id}/desk/{product}/bookings",
                                payload=body, handler=handler)


@brand_router.post("/desk/bookings/{booking_id}/payment-link", response_model=PaymentLinkOut,
                   summary="Agent desk: a link for the customer to pay by card on the agency's site (emailed)")
async def desk_payment_link(tenant_id: UUID, booking_id: UUID, body: PaymentLinkIn, principal: CurrentPrincipal,
                            uow: Uow) -> PaymentLinkOut:
    return await desk.payment_link(uow, tenant_id, booking_id, email=body.email)


@brand_router.get("/earnings", response_model=AgencyStatement,
                  summary="The agency's earnings statement: earned, refunded, bills, payouts and what is owed now")
async def brand_earnings(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow,
                         date_from: date | None = Query(None, alias="from"),
                         date_to: date | None = Query(None, alias="to"), format: Format = "json"):
    await brands.require_brand(uow, tenant_id, "invoices.read", staff_permission="tenants.read")
    s = await earnings.statement(uow, tenant_id, *_period(date_from, date_to))
    return csv_response(s.lines, "agency-earnings.csv", AgencyEarningLine) if format == "csv" else s


@brand_router.get("/payouts", response_model=list[AgencyPayoutOut], summary="Payouts of the agency's earnings")
async def brand_payouts(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow, format: Format = "json"):
    await brands.require_brand(uow, tenant_id, "invoices.read", staff_permission="tenants.read")
    rows = await earnings.payouts(uow, tenant_id)
    return csv_response(rows, "agency-payouts.csv", AgencyPayoutOut) if format == "csv" else rows


@brand_router.get("/subscription", response_model=list[SubscriptionOut],
                  summary="Current and past subscriptions, newest first")
async def brand_subscriptions(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[SubscriptionOut]:
    await brands.require_brand(uow, tenant_id, "invoices.read", staff_permission="tenants.read")
    return await billing.subscriptions(uow, tenant_id)


@brand_router.get("/suppliers", response_model=list[BrandSupplierOut],
                  summary="Suppliers the platform allows for white-label, and whether this storefront uses them")
async def brand_suppliers(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[BrandSupplierOut]:
    await brands.require_brand(uow, tenant_id, staff_permission="tenants.read")
    return await suppliers.list_suppliers(uow, tenant_id)


@brand_router.put("/suppliers/{provider_id}", response_model=BrandSupplierOut,
                  summary="Switch a supplier on or off for this storefront, or change its priority")
async def set_brand_supplier(tenant_id: UUID, provider_id: UUID, body: BrandSupplierIn, principal: CurrentPrincipal,
                             uow: Uow) -> BrandSupplierOut:
    await brands.require_brand(uow, tenant_id)
    return await suppliers.set_supplier(uow, tenant_id, provider_id, body)


@brand_router.get("/bills", response_model=list[BillOut], summary="Subscription bills from the platform")
async def brand_bills(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow, format: Format = "json"):
    await brands.require_brand(uow, tenant_id, "invoices.read", staff_permission="tenants.read")
    rows = await billing.bills(uow, tenant_id=tenant_id)
    return csv_response(rows, "subscription-bills.csv", BillOut) if format == "csv" else rows


@brand_router.get("/bills/{bill_id}", response_model=BillOut, summary="A subscription bill")
async def brand_bill(tenant_id: UUID, bill_id: UUID, principal: CurrentPrincipal, uow: Uow) -> BillOut:
    await brands.require_brand(uow, tenant_id, "invoices.read", staff_permission="tenants.read")
    return await billing.bill(uow, bill_id, tenant_id)


@brand_router.get("/bills/{bill_id}/pdf", response_class=Response, summary="A subscription bill as a PDF",
                  responses={200: {"content": {"application/pdf": {}}}})
async def brand_bill_pdf(tenant_id: UUID, bill_id: UUID, principal: CurrentPrincipal, uow: Uow) -> Response:
    await brands.require_brand(uow, tenant_id, "invoices.read", staff_permission="tenants.read")
    b = await billing.bill(uow, bill_id, tenant_id)
    return Response(billing.bill_pdf(b), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{b.bill_number}.pdf"'})


# ==================================================================== staff ==
@admin_router.get("/tenants", response_model=list[TenantSummary], summary="Every brand (and the platform)")
async def list_tenants(principal: CurrentPrincipal, uow: Uow) -> list[TenantSummary]:
    await require_permission(uow, "tenants.read")
    return await tenants.list_tenants(uow)


@admin_router.post("/tenants", status_code=201, response_model=TenantDetail,
                   summary="Onboard a brand: tenant, subdomain, plan (with trial) and its first administrator")
async def create_tenant(body: TenantCreate, request: Request, principal: CurrentPrincipal, uow: Uow,
                        idempotency_key: IdempotencyKey) -> JSONResponse:
    await require_permission(uow, "tenants.manage")

    async def handler() -> tuple[int, TenantDetail]:
        return 201, await tenants.create(uow, body)

    return await run_idempotent(uow, request, scope="POST /v1/admin/tenants", payload=body, handler=handler)


@admin_router.patch("/tenants/{tenant_id}", response_model=TenantDetail, summary="Name and contact details")
async def update_tenant(tenant_id: UUID, body: TenantUpdate, principal: CurrentPrincipal, uow: Uow) -> TenantDetail:
    await require_permission(uow, "tenants.manage")
    return await tenants.update(uow, tenant_id, body)


@admin_router.put("/tenants/{tenant_id}/allowed-products", response_model=BrandSettings,
                  summary="Products this brand may sell (the brand chooses which of them its storefront shows)")
async def put_allowed_products(tenant_id: UUID, body: AllowedProductsIn, principal: CurrentPrincipal,
                               uow: Uow) -> BrandSettings:
    await require_permission(uow, "tenants.manage")
    await brands.require_brand(uow, tenant_id, staff_permission="tenants.manage")
    return await access.set_allowed_products(uow, tenant_id, list(body.allowed_products))


@admin_router.get("/tenants/{tenant_id}/themes", response_model=TenantThemes,
                  summary="Themes this brand may use, and the one it uses")
async def tenant_themes(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow) -> TenantThemes:
    await require_permission(uow, "tenants.read")
    await brands.require_brand(uow, tenant_id, staff_permission="tenants.read")
    return await themes.tenant_access(uow, tenant_id)


@admin_router.put("/tenants/{tenant_id}/themes", response_model=TenantThemes,
                  summary="Set the themes this brand may use (409 theme_in_use if its current theme is left out)")
async def put_tenant_themes(tenant_id: UUID, body: TenantThemesIn, principal: CurrentPrincipal,
                            uow: Uow) -> TenantThemes:
    await require_permission(uow, "tenants.manage")
    await brands.require_brand(uow, tenant_id, staff_permission="tenants.manage")
    return await themes.grant(uow, tenant_id, body.theme_ids)


@admin_router.get("/themes", response_model=list[ThemeOut], summary="The website theme library")
async def list_themes(principal: CurrentPrincipal, uow: Uow) -> list[ThemeOut]:
    await require_permission(uow, "tenants.read")
    return await themes.list_themes(uow)


@admin_router.post("/themes", response_model=ThemeOut, status_code=201,
                   summary="Make a theme by copying one and changing its colours, fonts and shapes")
async def copy_theme(body: ThemeCopyIn, principal: CurrentPrincipal, uow: Uow) -> ThemeOut:
    await require_permission(uow, "tenants.manage")
    return await themes.copy(uow, body)


@admin_router.patch("/themes/{theme_id}", response_model=ThemeOut,
                    summary="Rename, describe, retire or bring back a theme; restyle a copy")
async def update_theme(theme_id: UUID, body: ThemeUpdate, principal: CurrentPrincipal, uow: Uow) -> ThemeOut:
    await require_permission(uow, "tenants.manage")
    return await themes.update(uow, theme_id, body)


@admin_router.get("/tenants/{tenant_id}/suppliers", response_model=list[AgencySupplierOut],
                  summary="White-label suppliers and whether this brand may use each")
async def agency_suppliers(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[AgencySupplierOut]:
    await require_permission(uow, "tenants.read")
    await brands.require_brand(uow, tenant_id, staff_permission="tenants.read")
    return await access.list_suppliers(uow, tenant_id)


@admin_router.put("/tenants/{tenant_id}/suppliers/{provider_id}", response_model=AgencySupplierOut,
                  summary="Allow or block a supplier for this brand")
async def put_agency_supplier(tenant_id: UUID, provider_id: UUID, body: AgencySupplierIn,
                              principal: CurrentPrincipal, uow: Uow) -> AgencySupplierOut:
    await require_permission(uow, "tenants.manage")
    await brands.require_brand(uow, tenant_id, staff_permission="tenants.manage")
    return await access.set_supplier_allowed(uow, tenant_id, provider_id, body.allowed)


@admin_router.get("/domain-requests", response_model=list[DomainRequest],
                  summary="Agencies' custom domains (default: those waiting for approval)")
async def domain_requests(principal: CurrentPrincipal, uow: Uow,
                          status: Literal["requested", "rejected", "pending", "verified", "failed", "all"] = "requested"
                          ) -> list[DomainRequest]:
    await require_permission(uow, "tenants.read")
    return await domains.list_requests(uow, None if status == "all" else status)


@admin_router.post("/domain-requests/{domain_id}/approve", response_model=DomainRequest,
                   summary="Approve an agency's domain; they are emailed the DNS records")
async def approve_domain(domain_id: UUID, body: DomainReview, principal: CurrentPrincipal, uow: Uow) -> DomainRequest:
    await require_permission(uow, "tenants.manage")
    enforce_staff_mfa(uow)
    return await domains.approve(uow, domain_id, (body.note or "").strip() or None)


@admin_router.post("/domain-requests/{domain_id}/reject", response_model=DomainRequest,
                   summary="Reject an agency's domain with a reason they see")
async def reject_domain(domain_id: UUID, body: DomainReview, principal: CurrentPrincipal, uow: Uow) -> DomainRequest:
    await require_permission(uow, "tenants.manage")
    enforce_staff_mfa(uow)
    reason = (body.note or "").strip()
    if len(reason) < 3:
        raise Unprocessable("Give the agency a reason", extra={"code": "reason_required"})
    return await domains.reject(uow, domain_id, reason)


@admin_router.post("/tenants/{tenant_id}/activate", response_model=TenantDetail, summary="Put the brand live")
async def activate_tenant(tenant_id: UUID, principal: CurrentPrincipal, uow: Uow) -> TenantDetail:
    await require_permission(uow, "tenants.manage")
    return await tenants.activate(uow, tenant_id)


@admin_router.post("/tenants/{tenant_id}/suspend", response_model=TenantDetail,
                   summary="Take the storefront offline")
async def suspend_tenant(tenant_id: UUID, body: StatusChange, principal: CurrentPrincipal, uow: Uow) -> TenantDetail:
    await require_permission(uow, "tenants.manage")
    return await tenants.suspend(uow, tenant_id, body)


@admin_router.put("/tenants/{tenant_id}/subscription", response_model=SubscriptionOut,
                  summary="Move the brand to a plan from today")
async def change_plan(tenant_id: UUID, body: SubscriptionChange, principal: CurrentPrincipal,
                      uow: Uow) -> SubscriptionOut:
    await require_permission(uow, "tenants.manage")
    return await billing.subscribe(uow, tenant_id, body)


@admin_router.get("/subscription-plans", response_model=list[PlanOut], summary="White-label plans")
async def list_plans(principal: CurrentPrincipal, uow: Uow) -> list[PlanOut]:
    await require_permission(uow, "tenants.read")
    return await billing.list_plans(uow)


@admin_router.post("/subscription-plans", status_code=201, response_model=PlanOut, summary="Add a plan")
async def create_plan(body: PlanIn, principal: CurrentPrincipal, uow: Uow) -> PlanOut:
    await require_permission(uow, "tenants.manage")
    return await billing.create_plan(uow, body)


@admin_router.patch("/subscription-plans/{plan_id}", response_model=PlanOut,
                    summary="Rename or retire a plan (prices are fixed once brands subscribe)")
async def update_plan(plan_id: UUID, body: PlanUpdate, principal: CurrentPrincipal, uow: Uow) -> PlanOut:
    await require_permission(uow, "tenants.manage")
    return await billing.update_plan(uow, plan_id, body)


@admin_router.get("/tenant-bills", response_model=list[BillOut], summary="Subscription bills for every brand")
async def list_bills(principal: CurrentPrincipal, uow: Uow, tenant_id: UUID | None = None,
                     status: Literal["open", "paid", "overdue"] | None = None,
                     format: Format = "json"):
    await require_permission(uow, "invoices.read")
    rows = await billing.bills(uow, tenant_id=tenant_id, status=status)
    return csv_response(rows, "subscription-bills.csv", BillOut) if format == "csv" else rows


@admin_router.post("/tenant-bills/run", status_code=201, response_model=list[BillOut],
                   summary="Bill brands for a month that has ended (the monthly run does this on the 1st)")
async def run_bills(body: BillRunIn, principal: CurrentPrincipal, uow: Uow) -> list[BillOut]:
    await require_permission(uow, "invoices.manage")
    ids = await billing.run(uow, body.month, body.tenant_id, principal.user_id)
    return [await billing.bill(uow, i) for i in ids]


@admin_router.get("/tenant-bills/{bill_id}/pdf", response_class=Response, summary="A brand's bill as a PDF",
                  responses={200: {"content": {"application/pdf": {}}}})
async def bill_pdf(bill_id: UUID, principal: CurrentPrincipal, uow: Uow) -> Response:
    await require_permission(uow, "tenants.read")
    b = await billing.bill(uow, bill_id)
    return Response(billing.bill_pdf(b), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{b.bill_number}.pdf"'})


@admin_router.post("/tenant-bills/{bill_id}/paid", response_model=BillOut, summary="Record the brand's payment")
async def bill_paid(bill_id: UUID, body: BillPaid, principal: CurrentPrincipal, uow: Uow) -> BillOut:
    await require_permission(uow, "invoices.manage")
    return await billing.mark_paid(uow, bill_id, body.reference)


@admin_router.get("/agency-earnings", response_model=list[AgencyBalance],
                  summary="What each white-label agency is owed now, per currency")
async def agency_balances(principal: CurrentPrincipal, uow: Uow) -> list[AgencyBalance]:
    await require_permission(uow, "invoices.read")
    return await earnings.balances(uow)


@admin_router.get("/agency-payouts", response_model=list[AgencyPayoutOut], summary="Payouts to white-label agencies")
async def agency_payouts(principal: CurrentPrincipal, uow: Uow, tenant_id: UUID | None = None,
                         format: Format = "json"):
    await require_permission(uow, "invoices.read")
    rows = await earnings.payouts(uow, tenant_id)
    return csv_response(rows, "agency-payouts.csv", AgencyPayoutOut) if format == "csv" else rows


@admin_router.post("/tenants/{tenant_id}/payouts", status_code=201, response_model=AgencyPayoutOut,
                   summary="Record a payout of the agency's earnings in one currency (open bills are deducted)")
async def pay_agency(tenant_id: UUID, body: AgencyPayoutIn, request: Request, principal: CurrentPrincipal, uow: Uow,
                     idempotency_key: IdempotencyKey) -> JSONResponse:
    await require_permission(uow, "invoices.manage")

    async def handler() -> tuple[int, AgencyPayoutOut]:
        return 201, await earnings.pay_out(uow, tenant_id, body)

    return await run_idempotent(uow, request, scope=f"POST /v1/admin/tenants/{tenant_id}/payouts", payload=body,
                                handler=handler)


@public_router.get("/pay/{token}", response_model=BookingOut, summary="A booking opened from its payment link")
async def booking_by_link(token: str, request: Request, uow: Uow) -> BookingOut:
    await ratelimit.enforce("pay-link", get_request_info().ip_address or "unknown", limit=60, window_seconds=900)
    return await desk.booking_by_link(uow, request, token)


@public_router.post("/pay/{token}", response_model=BookingOut,
                    summary="Pay a booking by card from its payment link (no sign-in)")
async def pay_by_link(token: str, body: PayByLinkIn, request: Request, uow: Uow) -> BookingOut:
    await ratelimit.enforce("pay-link-pay", get_request_info().ip_address or "unknown", limit=10, window_seconds=900)
    return await desk.pay_by_link(uow, request, token, body.payment_token)
