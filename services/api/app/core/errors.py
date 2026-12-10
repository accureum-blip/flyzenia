"""Error model. Every error response is RFC 9457 problem+json with a stable `code`."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.context import get_request_info
from app.core.logging import get_logger

log = get_logger(__name__)


class AppError(Exception):
    status_code = 400
    code = "bad_request"
    title = "Bad request"

    def __init__(self, detail: str | None = None, *, extra: dict[str, Any] | None = None) -> None:
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        self.extra = extra or {}


class Unauthenticated(AppError):
    status_code, code, title = 401, "unauthenticated", "Authentication required"


class Forbidden(AppError):
    status_code, code, title = 403, "forbidden", "Not permitted"


class NotFound(AppError):
    status_code, code, title = 404, "not_found", "Not found"


class Conflict(AppError):
    status_code, code, title = 409, "conflict", "Conflict"


class Unprocessable(AppError):
    status_code, code, title = 422, "unprocessable", "Unprocessable request"


class TooManyRequests(AppError):
    status_code, code, title = 429, "rate_limited", "Too many requests"


class IdempotencyKeyMissing(AppError):
    status_code, code, title = 400, "idempotency_key_missing", "Idempotency-Key header is required"


class IdempotencyKeyReused(AppError):
    status_code, code = 422, "idempotency_key_reused"
    title = "Idempotency-Key was already used with a different request"


class IdempotencyInProgress(AppError):
    status_code, code = 409, "idempotency_in_progress"
    title = "A request with this Idempotency-Key is still being processed"


def _problem(status: int, code: str, title: str, detail: str | None, extra: dict[str, Any] | None = None):
    body: dict[str, Any] = {
        "type": f"https://errors.flyzenia.dev/{code}",
        "title": title,
        "status": status,
        "code": code,
        "detail": detail,
        "correlation_id": get_request_info().correlation_id,
    }
    if extra:
        body.update(extra)
    return JSONResponse(body, status_code=status, media_type="application/problem+json")


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        return _problem(exc.status_code, exc.code, exc.title, exc.detail, exc.extra)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        errors = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return _problem(422, "validation_error", "Validation failed", None, {"errors": errors})

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        return _problem(exc.status_code, "http_error", str(exc.detail), None)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        log.exception("unhandled_error", error_type=type(exc).__name__)
        return _problem(500, "internal_error", "Internal server error", None)
