"""Request-scoped context (correlation id, client info) shared by logs, audit and workers."""

from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RequestInfo:
    correlation_id: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None


_request_info: ContextVar[RequestInfo] = ContextVar("request_info", default=RequestInfo())  # noqa: B039 - frozen dataclass


def get_request_info() -> RequestInfo:
    return _request_info.get()


def set_request_info(info: RequestInfo) -> object:
    return _request_info.set(info)


def reset_request_info(token: object) -> None:
    _request_info.reset(token)  # type: ignore[arg-type]
