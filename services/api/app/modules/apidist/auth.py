"""API-key authentication for the distribution API (blueprint §4.6, §6.3, §14).

* Keys look like `fz_live_<8 chars>_<secret>` (or `fz_test_…` for the sandbox). Only a SHA-256 hash is stored;
  the 16-character prefix identifies the key in the console and in logs. API keys never grant console access:
  they are not Supabase users.
* Every request is checked against the key (not revoked or expired), its client (active, address allowed), the
  client's partner (active) and the key's scopes, then rate limited per client and metered (app.modules.apidist.usage).
"""

import hashlib
import hmac
import ipaddress
import re
import secrets
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyHeader

from app.core.context import get_request_info
from app.core.db import UnitOfWork
from app.core.errors import Forbidden, TooManyRequests, Unauthenticated
from app.core.runtime import runtime
from app.modules.apidist import usage

KEY_HEADER = "X-API-Key"
KEY_RE = re.compile(r"^(fz_(live|test)_[a-z0-9]{8})_[A-Za-z0-9_-]{32,64}$")
RESPONSE_HEADERS = "response_headers"   # request.state key, added to the response by RequestContextMiddleware

api_key_header = APIKeyHeader(name=KEY_HEADER, auto_error=False, scheme_name="ApiKey",
                              description="Your API key, e.g. `fz_live_ab12cd34_…`. Keep it secret.")


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def generate_key(environment: str = "live") -> tuple[str, str, str]:
    """A new key: (full key, prefix, hash). The full key is shown once. Test keys start fz_test_."""
    assert environment in ("live", "test")
    prefix = f"fz_{environment}_" + "".join(secrets.choice("abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(8))
    key = f"{prefix}_{secrets.token_urlsafe(32)}"
    return key, prefix, hash_key(key)


@dataclass(frozen=True, slots=True)
class ApiCaller:
    key_id: UUID
    key_prefix: str
    scopes: frozenset[str]
    client_id: UUID
    client_name: str
    tenant_id: UUID
    customer_id: UUID
    partner_id: UUID
    partner_name: str
    currency: str
    plan_code: str | None
    requests_per_minute: int
    searches_per_day: int | None
    sandbox: bool = False


_CALLER_SQL = """
    select k.id as key_id, k.prefix, k.key_hash, k.scopes, k.expires_at, k.revoked_at, k.environment,
           c.id as client_id, c.name as client_name, c.status as client_status, c.allowed_ips, c.tenant_id,
           c.customer_id, c.partner_id, p.status::text as partner_status,
           coalesce(p.trading_name, p.legal_name) as partner_name, p.currency,
           s.requests_per_minute, s.searches_per_day, pl.code as plan_code
    from public.api_keys k
    join public.api_clients c on c.id = k.api_client_id
    join public.b2b_partners p on p.id = c.partner_id
    left join public.api_subscriptions s on s.api_client_id = c.id and s.ends_on is null
    left join public.api_plans pl on pl.id = s.plan_id
    where k.prefix = :prefix
"""


def ip_allowed(ip: str | None, networks: list[Any] | None) -> bool:
    if not networks:
        return True
    if ip is None:
        return False
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(address in ipaddress.ip_network(str(n), strict=False) for n in networks)


def _set_headers(request: Request, headers: dict[str, str]) -> None:
    current = getattr(request.state, RESPONSE_HEADERS, None) or {}
    setattr(request.state, RESPONSE_HEADERS, current | headers)


async def authenticate(uow: UnitOfWork, request: Request, key: str | None) -> ApiCaller:
    invalid = Unauthenticated("Send a valid API key in the X-API-Key header", extra={"code": "invalid_api_key"})
    match = KEY_RE.match(key or "")
    if key is None or match is None:
        raise invalid
    async with uow.system():
        row = (await uow.execute(_CALLER_SQL, {"prefix": match.group(1)})).first()
    if row is None or not hmac.compare_digest(row.key_hash, hash_key(key)):
        raise invalid
    if row.revoked_at is not None or (row.expires_at is not None and row.expires_at <= datetime.now(UTC)):
        raise invalid
    if row.client_status != "active":
        raise Forbidden("This API client is suspended", extra={"code": "client_suspended"})
    if row.partner_status != "active":
        raise Forbidden("The partner account behind this API client is not active", extra={"code": "partner_inactive"})
    ip = get_request_info().ip_address
    if not ip_allowed(ip, row.allowed_ips):
        raise Forbidden("Requests from this address are not allowed for this API client",
                        extra={"code": "ip_not_allowed"})
    if row.requests_per_minute is None:
        raise Forbidden("This API client has no plan", extra={"code": "no_plan"})

    caller = ApiCaller(
        key_id=row.key_id, key_prefix=row.prefix, scopes=frozenset(row.scopes), client_id=row.client_id,
        client_name=row.client_name, tenant_id=row.tenant_id, customer_id=row.customer_id, partner_id=row.partner_id,
        partner_name=row.partner_name, currency=row.currency.strip(), plan_code=row.plan_code,
        requests_per_minute=row.requests_per_minute, searches_per_day=row.searches_per_day,
        sandbox=row.environment == "test")
    uow.api_client_id = caller.client_id
    await _rate_limit(request, caller)
    if not caller.sandbox:   # sandbox traffic is not metered or billed
        await usage.count(caller.client_id, "requests")
    await _touch(uow, caller, ip)
    return caller


def sliding_count(previous: int, current: int, elapsed: float) -> float:
    """Requests in the last 60 seconds, estimated from two fixed windows: the previous minute's count weighted by
    how much of it still overlaps the sliding window, plus the current minute's count."""
    return previous * max(0.0, 1 - elapsed / 60) + current


async def _rate_limit(request: Request, caller: ApiCaller) -> None:
    """Sliding one-minute window per client, shared by all its keys. Rejected requests do not use up the
    allowance, so a client that backs off is let in again as soon as the window slides."""
    redis = runtime().redis
    now = time.time()
    window = int(now // 60)
    rkey, prev_key = f"apirl:{caller.client_id}:{window}", f"apirl:{caller.client_id}:{window - 1}"
    limit = caller.requests_per_minute
    raw_previous, raw_current = await redis.mget(prev_key, rkey)
    previous, current = int(raw_previous or 0), int(raw_current or 0)
    estimate = sliding_count(previous, current + 1, now - window * 60)
    if estimate > limit:
        # Seconds until enough of the previous minute has slid out (or the next minute starts).
        wait = 60 - (now - window * 60) if previous == 0 else \
            max(0.0, (1 - (limit - current - 1) / previous) * 60 - (now - window * 60))
        retry = min(60, max(1, int(wait) + 1))
        await usage.count(caller.client_id, "rejected")
        _set_headers(request, {"X-RateLimit-Limit": str(limit), "X-RateLimit-Remaining": "0",
                               "X-RateLimit-Reset": str(int(now) + retry), "Retry-After": str(retry)})
        raise TooManyRequests(f"Rate limit of {limit} requests per minute exceeded",
                              extra={"limit": limit, "reset": int(now) + retry})
    async with redis.pipeline(transaction=True) as pipe:
        pipe.incr(rkey)
        pipe.expire(rkey, 180)
        await pipe.execute()
    _set_headers(request, {"X-RateLimit-Limit": str(limit),
                           "X-RateLimit-Remaining": str(max(0, int(limit - estimate))),
                           "X-RateLimit-Reset": str((window + 1) * 60)})


async def check_search_quota(request: Request, caller: ApiCaller) -> None:
    """Daily search cap (look-to-book protection); counts the search. Sandbox searches are not counted."""
    if caller.sandbox:
        return
    searches = await usage.count(caller.client_id, "searches")
    if caller.searches_per_day is not None and searches > caller.searches_per_day:
        await usage.count(caller.client_id, "rejected")
        seconds_left = 86400 - int(time.time()) % 86400
        _set_headers(request, {"Retry-After": str(seconds_left)})
        raise TooManyRequests(f"Daily search limit of {caller.searches_per_day} reached",
                              extra={"code": "search_quota_exceeded", "limit": caller.searches_per_day})


async def _touch(uow: UnitOfWork, caller: ApiCaller, ip: str | None) -> None:
    """Record when a key was last used, at most once a minute."""
    if await runtime().redis.set(f"apikeyused:{caller.key_id}", "1", ex=60, nx=True):
        async with uow.system():
            await uow.execute("update public.api_keys set last_used_at = now(), last_used_ip = cast(:ip as inet) "
                              "where id = :id", {"id": caller.key_id, "ip": ip})


# ------------------------------------------------------------- dependencies --
async def get_api_uow(request: Request) -> AsyncIterator[UnitOfWork]:
    """A unit of work without a user: API routes never accept Supabase sessions."""
    async with request.app.state.db.unit_of_work(None) as uow:
        yield uow


ApiUow = Annotated[UnitOfWork, Depends(get_api_uow)]
ApiKey = Annotated[str | None, Security(api_key_header)]


def scoped(scope: str) -> Callable[..., Awaitable[ApiCaller]]:
    async def dependency(request: Request, uow: ApiUow, key: ApiKey) -> ApiCaller:
        caller = await authenticate(uow, request, key)
        if scope not in caller.scopes:
            raise Forbidden(f"This API key lacks the '{scope}' scope", extra={"code": "insufficient_scope"})
        return caller

    return dependency


async def any_key(request: Request, uow: ApiUow, key: ApiKey) -> ApiCaller:
    return await authenticate(uow, request, key)
