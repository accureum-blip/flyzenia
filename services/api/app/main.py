from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from app.core.config import get_settings
from app.core.db import Database, build_engine
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.modules.admin.router import router as admin_router
from app.modules.health.router import router as health_router
from app.modules.identity.router import router as identity_router
from app.modules.tenants.router import router as tenants_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    app.state.db = Database(build_engine(settings))
    app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        yield
    finally:
        await app.state.db.dispose()
        await app.state.redis.aclose()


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
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Correlation-Id"],
        expose_headers=["X-Correlation-Id", "Idempotent-Replayed"],
    )
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)

    for router in (health_router, identity_router, tenants_router, admin_router):
        app.include_router(router)
    return app


app = create_app()
