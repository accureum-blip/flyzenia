import importlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.runtime import create_runtime
from app.modules.admin.dashboard import router as dashboard_router
from app.modules.admin.partner_view import router as partner_view_router
from app.modules.admin.router import router as admin_router
from app.modules.admin.settings import router as settings_admin_router
from app.modules.admin.users import router as users_admin_router
from app.modules.agency.router import router as agency_router
from app.modules.apidist import docs as api_docs
from app.modules.apidist.public import router as distribution_router
from app.modules.apidist.router import admin_router as api_admin_router
from app.modules.apidist.router import client_router as api_client_router
from app.modules.apidist.router import partner_router as api_partner_router
from app.modules.bookings.router import admin_router as admin_bookings_router
from app.modules.bookings.router import router as bookings_router
from app.modules.corporate.delegations import router as corporate_delegations_router
from app.modules.corporate.router import router as corporate_router
from app.modules.customers.my_travellers import router as my_travellers_router
from app.modules.customers.router import router as customers_admin_router
from app.modules.finance.router import admin_router as finance_admin_router
from app.modules.finance.router import partner_router as finance_partner_router
from app.modules.finance.saved_reports import router as saved_reports_router
from app.modules.finance.webhooks import router as payment_webhooks_router
from app.modules.funds.bank_transfers import admin_router as bank_transfers_admin_router
from app.modules.funds.bank_transfers import partner_router as bank_transfers_partner_router
from app.modules.funds.router import admin_router as funds_admin_router
from app.modules.funds.router import partner_router as funds_partner_router
from app.modules.health.router import router as health_router
from app.modules.identity.account import router as account_router
from app.modules.identity.router import router as identity_router
from app.modules.marketing.router import admin_router as marketing_admin_router
from app.modules.marketing.router import brand_router as marketing_brand_router
from app.modules.marketing.router import public_router as marketing_public_router
from app.modules.partners.router import admin_router as partners_admin_router
from app.modules.partners.router import portal_router as partner_portal_router
from app.modules.partners.router import public_router as partner_public_router
from app.modules.pricing.router import admin_router as pricing_admin_router
from app.modules.pricing.router import partner_router as pricing_partner_router
from app.modules.products.router import router as products_router
from app.modules.promotions.router import admin_router as promotions_admin_router
from app.modules.promotions.router import router as promotions_router
from app.modules.providers.router import router as providers_router
from app.modules.resellers.router import router as reseller_router
from app.modules.schedule_changes.router import router as schedule_changes_router
from app.modules.schedule_changes.router import webhook_router as supplier_webhooks_router
from app.modules.search.router import router as search_router
from app.modules.support.router import router as support_router
from app.modules.whitelabel.router import admin_router as tenants_admin_router
from app.modules.whitelabel.router import brand_router
from app.modules.whitelabel.router import public_router as tenants_public_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    importlib.import_module("app.jobs")  # register background jobs

    rt = create_runtime()
    app.state.db, app.state.redis = rt.db, rt.redis
    try:
        yield
    finally:
        await rt.close()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)

    app = FastAPI(
        title="Flyzenia API",
        version="0.1.0",
        description="Unified travel commerce platform: B2C, B2B, corporate, white-label and API distribution.",
        lifespan=lifespan,
        docs_url="/docs" if settings.environment != "production" else None,
        redoc_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Correlation-Id", "X-Storefront-Host",
                       "X-Currency", "X-API-Key", "X-Feed-Token", "X-Attribution"],
        expose_headers=["X-Correlation-Id", "Idempotent-Replayed", "X-RateLimit-Limit", "X-RateLimit-Remaining",
                        "X-RateLimit-Reset", "Retry-After"],
    )
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)

    for router in (health_router, identity_router, tenants_public_router, search_router, products_router,
                   bookings_router,
                   admin_router, admin_bookings_router, providers_router, partner_public_router, partners_admin_router,
                   partner_portal_router, agency_router, funds_partner_router, funds_admin_router,
                   pricing_admin_router, pricing_partner_router, corporate_router, reseller_router,
                   finance_admin_router, finance_partner_router, brand_router, tenants_admin_router,
                   api_admin_router, api_client_router, api_partner_router, distribution_router,
                   marketing_admin_router, marketing_public_router, marketing_brand_router, customers_admin_router,
                   support_router, users_admin_router, settings_admin_router,
                   account_router, dashboard_router, my_travellers_router,
                   bank_transfers_partner_router, bank_transfers_admin_router, corporate_delegations_router,
                   partner_view_router, payment_webhooks_router,
                   saved_reports_router, supplier_webhooks_router, schedule_changes_router,
                   promotions_router, promotions_admin_router):
        app.include_router(router)
    api_docs.install(app)
    return app


app = create_app()
