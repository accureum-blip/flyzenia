import re
import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.context import RequestInfo, reset_request_info, set_request_info
from app.core.logging import get_logger

log = get_logger("http")
CORRELATION_HEADER = "x-correlation-id"
_VALID_ID = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")


class RequestContextMiddleware:
    """Assigns/propagates a correlation id, records client info, logs each request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        incoming = headers.get(CORRELATION_HEADER, "")
        correlation_id = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        client = scope.get("client")
        token = set_request_info(RequestInfo(
            correlation_id=correlation_id,
            ip_address=client[0] if client else None,
            user_agent=headers.get("user-agent"),
        ))
        started = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                message.setdefault("headers", [])
                message["headers"].append((CORRELATION_HEADER.encode(), correlation_id.encode()))
                # Headers a handler asked for via request.state.response_headers (e.g. API rate limits),
                # added here so they also reach error responses.
                extra = (scope.get("state") or {}).get("response_headers") or {}
                existing = {k.lower() for k, _ in message["headers"]}
                for name, value in extra.items():
                    if name.lower().encode() not in existing:
                        message["headers"].append((name.encode(), str(value).encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            log.info("request", method=scope["method"], path=scope["path"], status=status_code,
                     duration_ms=round((time.perf_counter() - started) * 1000, 1))
            reset_request_info(token)
