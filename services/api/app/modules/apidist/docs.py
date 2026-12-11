"""Separate OpenAPI documents: the console API (/openapi.json) and the public distribution API (/api/v1/...).

The public document and its Swagger UI (/api/docs) are always served, also in production: they are what
integrators build against. The console schema excludes /api/ routes so the generated TypeScript client does not
carry them.
"""

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, JSONResponse

PUBLIC_PREFIX = "/api/v1"
PUBLIC_DESCRIPTION = """
Search, price and book flights from your own systems.

**Authentication.** Send your API key in the `X-API-Key` header. Keys are created in the Flyzenia console under
*API access*; each key has scopes (`search`, `bookings.read`, `bookings.write`, `bookings.cancel`).

**Limits.** Every response carries `X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Reset`.
Over the limit you get `429` with `Retry-After`. Plans may also cap searches per day.

**Retries.** `POST` operations that change bookings require an `Idempotency-Key` header. Repeating a request with
the same key returns the original result (`Idempotent-Replayed: true`).

**Flow.** `POST /flights/search` → optionally `GET /flights/offers/{id}` → `POST /bookings` (with the
`expected_total` you showed) → `POST /bookings/{id}/payments`. Ticketing happens in the background: subscribe to
webhooks (`booking.confirmed`, `booking.ticketed`, `booking.failed`, …) or poll `GET /bookings/{id}`.

**Webhooks** are signed: `Flyzenia-Signature: t=<unix>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>`. Reject
timestamps older than five minutes and treat `Flyzenia-Delivery` as an idempotency key.

**Errors** are RFC 9457 `application/problem+json` with a stable `code`.
"""


def _refs(node: Any, found: set[str]) -> None:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            found.add(ref.rsplit("/", 1)[1])
        for v in node.values():
            _refs(v, found)
    elif isinstance(node, list):
        for v in node:
            _refs(v, found)


def split(full: dict[str, Any], public: bool) -> dict[str, Any]:
    """The part of a generated schema for one audience, without component schemas nothing uses."""
    schema = dict(full)
    schema["paths"] = {p: v for p, v in full.get("paths", {}).items() if p.startswith(PUBLIC_PREFIX) == public}
    components = dict(full.get("components", {}))
    all_schemas = components.get("schemas", {})
    keep: set[str] = set()
    _refs(schema["paths"], keep)
    pending = set(keep)
    while pending:
        found: set[str] = set()
        for name in pending:
            _refs(all_schemas.get(name, {}), found)
        pending = found - keep
        keep |= found
    components["schemas"] = {k: v for k, v in all_schemas.items() if k in keep}
    if not public:
        components.pop("securitySchemes", None)
    schema["components"] = components
    return schema


def install(app: FastAPI) -> None:
    def _full(title: str, description: str | None, version: str, **extra: Any) -> dict[str, Any]:
        return get_openapi(title=title, version=version, description=description, routes=app.routes, **extra)

    def console_openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            app.openapi_schema = split(_full(app.title, app.description, app.version), public=False)
        return app.openapi_schema

    app.openapi = console_openapi  # type: ignore[method-assign]
    public_schema: dict[str, Any] = {}

    @app.get(f"{PUBLIC_PREFIX}/openapi.json", include_in_schema=False)
    async def public_openapi() -> JSONResponse:
        if not public_schema:
            public_schema.update(split(_full("Flyzenia Distribution API", PUBLIC_DESCRIPTION, "1.0.0",
                                             servers=[{"url": "/", "description": "This server"}]), public=True))
        return JSONResponse(public_schema)

    @app.get("/api/docs", include_in_schema=False)
    async def public_docs() -> HTMLResponse:
        return get_swagger_ui_html(openapi_url=f"{PUBLIC_PREFIX}/openapi.json", title="Flyzenia Distribution API")
