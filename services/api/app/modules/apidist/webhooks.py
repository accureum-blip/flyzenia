"""Webhooks for API clients (blueprint §4.6 "webhooks with signed payloads and retries").

Events are written by a database trigger when an API booking changes status (`app.queue_api_webhooks`), with one
delivery per subscribed active endpoint, in the same transaction as the change. The `webhooks.deliver` job sends
due deliveries; it is woken after booking changes and also runs every 30 seconds (Celery beat).

Each request is a JSON POST signed with the endpoint's secret:

    Flyzenia-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>

Receivers should check the signature, reject timestamps older than five minutes, answer 2xx quickly and treat
`Flyzenia-Delivery` / the event `id` as an idempotency key (a delivery can arrive more than once). Failed
deliveries are retried with backoff for about two days, then marked failed; they can be redelivered from the
console. Outside local/test, endpoints must use https and resolve to public addresses only.

Ordering: every event carries a `sequence` number that increases across all events. For one endpoint, an event about
a booking is not sent while an earlier event about the same booking is still waiting to be delivered, so a
receiver sees each booking's changes in order (unrelated bookings do not wait for each other).

An endpoint whose deliveries fail for good AUTO_DISABLE_AFTER times in a row is disabled, its waiting deliveries are
marked failed and the client's contact is told; re-enabling it in the console resets the count.
"""

import asyncio
import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx

from app.core import audit
from app.core.config import get_settings
from app.core.crypto import decrypt_pii, encrypt_pii
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.jobs import enqueue, job
from app.core.logging import get_logger
from app.core.runtime import runtime
from app.modules.apidist.clients import require_client
from app.modules.apidist.schemas import DeliveryOut, WebhookCreated, WebhookIn, WebhookOut, WebhookUpdate
from app.modules.notifications.service import queue_email

log = get_logger(__name__)
MAX_ENDPOINTS = 5
MAX_ATTEMPTS = 8
BACKOFF_SECONDS = (60, 300, 1800, 7200, 21600, 43200, 86400)   # after attempts 1..7 (about 2 days in all)
TIMEOUT_SECONDS = 10
USER_AGENT = "Flyzenia-Webhooks/1"
AUTO_DISABLE_AFTER = 5


def signature(secret: str, timestamp: int, body: bytes) -> str:
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={mac}"


def verify_signature(secret: str, header: str, body: bytes, *, tolerance: int = 300, now: int | None = None) -> bool:
    """Reference check for receivers (also used in tests)."""
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        ts = int(parts["t"])
    except (KeyError, ValueError):
        return False
    if abs((now or int(time.time())) - ts) > tolerance:
        return False
    return hmac.compare_digest(signature(secret, ts, body), f"t={ts},v1={parts.get('v1', '')}")


def _local() -> bool:
    return get_settings().environment in ("local", "test")


def _blocked(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return not ip.is_global or ip.is_multicast


def check_url(url: str) -> str:
    """https and a real host name outside local/test; no credentials in the URL."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise Unprocessable("Give a full URL, e.g. https://example.com/webhooks", extra={"code": "invalid_url"})
    if parts.username or parts.password:
        raise Unprocessable("The URL must not contain credentials", extra={"code": "invalid_url"})
    if not _local():
        if parts.scheme != "https":
            raise Unprocessable("Webhook URLs must use https", extra={"code": "invalid_url"})
        host = parts.hostname.lower()
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            raise Unprocessable("Webhook URLs must point to a public host", extra={"code": "invalid_url"})
        try:
            if _blocked(host):
                raise Unprocessable("Webhook URLs must point to a public host", extra={"code": "invalid_url"})
        except ValueError:
            pass   # a host name; resolved and checked again before every delivery
    return url.strip()


async def _resolves_publicly(host: str, port: int) -> bool:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return False
    return bool(infos) and not any(_blocked(str(info[4][0])) for info in infos)


def _new_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


# --------------------------------------------------------------- endpoints --
ENDPOINT_SQL = """
    select e.id, e.url, e.description, e.events, e.status, e.created_at, e.consecutive_failures,
           e.disabled_reason, e.disabled_at,
           (select count(*) from public.webhook_deliveries d where d.endpoint_id = e.id
              and d.status = 'pending')::int as pending,
           (select count(*) from public.webhook_deliveries d where d.endpoint_id = e.id
              and d.status = 'failed')::int as failed
    from public.webhook_endpoints e
"""


def _endpoint(r: Any) -> WebhookOut:
    return WebhookOut(**{**r._mapping, "events": list(r.events)})


async def list_endpoints(uow: UnitOfWork, client_id: UUID) -> list[WebhookOut]:
    await require_client(uow, client_id)
    async with uow.system():
        rows = (await uow.execute(ENDPOINT_SQL + " where e.api_client_id = :c order by e.created_at",
                                  {"c": client_id})).all()
    return [_endpoint(r) for r in rows]


async def _endpoint_row(uow: UnitOfWork, client_id: UUID, endpoint_id: UUID) -> Any:
    async with uow.system():
        row = (await uow.execute(ENDPOINT_SQL + " where e.id = :id and e.api_client_id = :c",
                                 {"id": endpoint_id, "c": client_id})).first()
    if row is None:
        raise NotFound("Webhook endpoint not found")
    return row


async def create_endpoint(uow: UnitOfWork, client_id: UUID, body: WebhookIn) -> WebhookCreated:
    await require_client(uow, client_id)
    assert uow.principal is not None
    url = check_url(body.url)
    secret = _new_secret()
    async with uow.system():
        n = (await uow.execute("select count(*) from public.webhook_endpoints where api_client_id = :c",
                               {"c": client_id})).scalar_one()
        if n >= MAX_ENDPOINTS:
            raise Conflict(f"A client can have at most {MAX_ENDPOINTS} webhook endpoints",
                           extra={"code": "endpoint_limit"})
        eid = (await uow.execute(
            """insert into public.webhook_endpoints (api_client_id, url, description, events, secret_enc, created_by)
               values (:c, :u, :d, cast(:ev as text[]), :s, :by) returning id""",
            {"c": client_id, "u": url, "d": body.description, "ev": sorted(set(body.events)),
             "s": encrypt_pii(secret), "by": uow.principal.user_id})).scalar_one()
    await audit.record(uow, action="webhook.created", resource_type="api_client", resource_id=client_id,
                       after={"endpoint_id": str(eid), "url": url, "events": sorted(set(body.events))})
    row = await _endpoint_row(uow, client_id, eid)
    return WebhookCreated(**_endpoint(row).model_dump(), secret=secret)


async def update_endpoint(uow: UnitOfWork, client_id: UUID, endpoint_id: UUID, body: WebhookUpdate) -> WebhookOut:
    await require_client(uow, client_id)
    await _endpoint_row(uow, client_id, endpoint_id)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if "url" in changes:
        changes["url"] = check_url(changes["url"])
    if "events" in changes:
        changes["events"] = sorted(set(changes["events"]))
    if changes:
        sets = ", ".join(f"{k} = cast(:{k} as text[])" if k == "events" else f"{k} = :{k}" for k in changes)
        if changes.get("status") == "active":
            sets += ", consecutive_failures = 0, disabled_reason = null, disabled_at = null"
        async with uow.system():
            await uow.execute(f"update public.webhook_endpoints set {sets} where id = :id",
                              {**changes, "id": endpoint_id})
        await audit.record(uow, action="webhook.updated", resource_type="api_client", resource_id=client_id,
                           after={"endpoint_id": str(endpoint_id), **changes})
    return _endpoint(await _endpoint_row(uow, client_id, endpoint_id))


async def delete_endpoint(uow: UnitOfWork, client_id: UUID, endpoint_id: UUID) -> None:
    await require_client(uow, client_id)
    row = await _endpoint_row(uow, client_id, endpoint_id)
    async with uow.system():
        await uow.execute("delete from public.webhook_endpoints where id = :id", {"id": endpoint_id})
    await audit.record(uow, action="webhook.deleted", resource_type="api_client", resource_id=client_id,
                       before={"endpoint_id": str(endpoint_id), "url": row.url})


async def rotate_secret(uow: UnitOfWork, client_id: UUID, endpoint_id: UUID) -> WebhookCreated:
    await require_client(uow, client_id)
    await _endpoint_row(uow, client_id, endpoint_id)
    secret = _new_secret()
    async with uow.system():
        await uow.execute("update public.webhook_endpoints set secret_enc = :s where id = :id",
                          {"s": encrypt_pii(secret), "id": endpoint_id})
    await audit.record(uow, action="webhook.secret_rotated", resource_type="api_client", resource_id=client_id,
                       after={"endpoint_id": str(endpoint_id)})
    row = await _endpoint_row(uow, client_id, endpoint_id)
    return WebhookCreated(**_endpoint(row).model_dump(), secret=secret)


async def send_test(uow: UnitOfWork, client_id: UUID, endpoint_id: UUID) -> DeliveryOut:
    """Queue a `ping` event to one endpoint."""
    await require_client(uow, client_id)
    await _endpoint_row(uow, client_id, endpoint_id)
    eid = uuid4()
    payload = {"id": str(eid), "type": "ping", "created_at": datetime.now(UTC).isoformat(),
               "data": {"message": "Test event from Flyzenia"}}
    async with uow.system():
        await uow.execute("insert into public.webhook_events (id, api_client_id, event_type, payload) "
                          "values (:id, :c, 'ping', cast(:p as jsonb))",
                          {"id": eid, "c": client_id, "p": json.dumps(payload)})
        did = (await uow.execute("insert into public.webhook_deliveries (event_id, endpoint_id) values (:e, :ep) "
                                 "returning id", {"e": eid, "ep": endpoint_id})).scalar_one()
    enqueue(uow, "webhooks.deliver")
    return (await deliveries(uow, client_id, delivery_id=did))[0]


DELIVERY_SQL = """
    select d.id, d.event_id, ev.event_type, d.endpoint_id, e.url, b.reference as booking_reference, d.status,
           d.attempts, d.next_attempt_at, d.last_status_code, d.last_error, d.delivered_at, d.created_at
    from public.webhook_deliveries d
    join public.webhook_events ev on ev.id = d.event_id
    join public.webhook_endpoints e on e.id = d.endpoint_id
    left join public.bookings b on b.id = ev.booking_id
    where ev.api_client_id = :c
"""


async def deliveries(uow: UnitOfWork, client_id: UUID, *, status: str | None = None, delivery_id: UUID | None = None,
                     limit: int = 100) -> list[DeliveryOut]:
    await require_client(uow, client_id)
    async with uow.system():
        rows = (await uow.execute(
            DELIVERY_SQL + """ and (cast(:s as text) is null or d.status = :s)
                               and (cast(:d as uuid) is null or d.id = :d)
                               order by d.created_at desc limit :n""",
            {"c": client_id, "s": status, "d": delivery_id, "n": limit})).all()
    return [DeliveryOut(**r._mapping) for r in rows]


async def redeliver(uow: UnitOfWork, client_id: UUID, delivery_id: UUID) -> DeliveryOut:
    """Send again from scratch (a new retry schedule)."""
    await require_client(uow, client_id)
    async with uow.system():
        row = (await uow.execute(
            """update public.webhook_deliveries d set status = 'pending', attempts = 0, next_attempt_at = now(),
                      delivered_at = null, locked_until = null, last_error = null
               from public.webhook_events ev
               where d.id = :id and ev.id = d.event_id and ev.api_client_id = :c returning d.id""",
            {"id": delivery_id, "c": client_id})).first()
    if row is None:
        raise NotFound("Delivery not found")
    await audit.record(uow, action="webhook.redelivered", resource_type="api_client", resource_id=client_id,
                       after={"delivery_id": str(delivery_id)})
    enqueue(uow, "webhooks.deliver")
    return (await deliveries(uow, client_id, delivery_id=delivery_id))[0]


# ---------------------------------------------------------------- delivery --
async def _claim(limit: int) -> list[Any]:
    async with runtime().db.unit_of_work(None) as uow:
        return list((await uow.execute(
            """update public.webhook_deliveries d set locked_until = now() + interval '2 minutes'
               from public.webhook_events ev, public.webhook_endpoints e
               where d.id in (select x.id from public.webhook_deliveries x
                              join public.webhook_events xe on xe.id = x.event_id
                              where x.status = 'pending' and x.next_attempt_at <= now()
                                and (x.locked_until is null or x.locked_until < now())
                                -- an earlier event about the same booking is still waiting for this endpoint
                                and not exists (
                                  select 1 from public.webhook_deliveries p
                                  join public.webhook_events pe on pe.id = p.event_id
                                  where p.endpoint_id = x.endpoint_id and p.status = 'pending'
                                    and pe.sequence < xe.sequence
                                    and coalesce(pe.booking_id, pe.sandbox_booking_id)
                                        = coalesce(xe.booking_id, xe.sandbox_booking_id))
                              order by xe.sequence limit :n for update of x skip locked)
                 and ev.id = d.event_id and e.id = d.endpoint_id
               returning d.id, d.attempts, d.endpoint_id, ev.event_type, ev.payload, e.url, e.secret_enc,
                         e.status as endpoint_status, e.api_client_id""",
            {"n": limit})).all())


async def _send(client: httpx.AsyncClient, d: Any) -> tuple[bool, int | None, str | None]:
    if d.endpoint_status != "active":
        return False, None, "endpoint disabled"
    parts = urlsplit(d.url)
    if not _local() and not await _resolves_publicly(parts.hostname or "", parts.port or 443):
        return False, None, "host does not resolve to a public address"
    body = json.dumps(d.payload, separators=(",", ":"), sort_keys=True).encode()
    headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT, "Flyzenia-Event": d.event_type,
               "Flyzenia-Delivery": str(d.id),
               "Flyzenia-Signature": signature(decrypt_pii(d.secret_enc) or "", int(time.time()), body)}
    try:
        res = await client.post(d.url, content=body, headers=headers)
    except httpx.HTTPError as exc:
        return False, None, f"{type(exc).__name__}: {exc}"[:300]
    if 200 <= res.status_code < 300:
        return True, res.status_code, None
    return False, res.status_code, f"HTTP {res.status_code}"


async def _record(d: Any, ok: bool, code: int | None, error: str | None) -> None:
    attempts = d.attempts + 1
    final = ok or attempts >= MAX_ATTEMPTS or error == "endpoint disabled"
    wait = BACKOFF_SECONDS[min(attempts, len(BACKOFF_SECONDS)) - 1]
    async with runtime().db.unit_of_work(None) as uow:
        await uow.execute(
            """update public.webhook_deliveries set attempts = :a, last_status_code = :code, last_error = :err,
                      locked_until = null, status = :status, delivered_at = :at, next_attempt_at = :next
               where id = :id""",
            {"id": d.id, "a": attempts, "code": code, "err": error,
             "status": "delivered" if ok else "failed" if final else "pending",
             "at": datetime.now(UTC) if ok else None,
             "next": datetime.now(UTC) + (timedelta(0) if final else timedelta(seconds=wait))})
        if ok:
            await uow.execute("update public.webhook_endpoints set consecutive_failures = 0 "
                              "where id = :e and consecutive_failures > 0", {"e": d.endpoint_id})
        elif final and error != "endpoint disabled":
            await _count_failure(uow, d.endpoint_id)


async def _count_failure(uow: UnitOfWork, endpoint_id: UUID) -> None:
    """A delivery failed for good: disable the endpoint after AUTO_DISABLE_AFTER in a row."""
    e = (await uow.execute(
        """update public.webhook_endpoints set consecutive_failures = consecutive_failures + 1
           where id = :e returning consecutive_failures, status, url, api_client_id""", {"e": endpoint_id})).one()
    if e.status != "active" or e.consecutive_failures < AUTO_DISABLE_AFTER:
        return
    reason = f"Disabled automatically after {e.consecutive_failures} deliveries in a row failed"
    await uow.execute(
        """update public.webhook_endpoints set status = 'disabled', disabled_reason = :r, disabled_at = now()
           where id = :e""", {"e": endpoint_id, "r": reason})
    await uow.execute(
        """update public.webhook_deliveries set status = 'failed', last_error = 'endpoint disabled', locked_until = null
           where endpoint_id = :e and status = 'pending'""", {"e": endpoint_id})
    c = (await uow.execute("select name, tenant_id, contact_email from public.api_clients where id = :c",
                           {"c": e.api_client_id})).one()
    await queue_email(uow, tenant_id=c.tenant_id, template="webhook_disabled", recipient=str(c.contact_email),
                      payload={"client": c.name, "url": e.url, "failures": str(e.consecutive_failures)},
                      dedupe_key=f"webhook-disabled:{endpoint_id}:{datetime.now(UTC):%Y%m%d%H%M}")
    await audit.record(uow, action="webhook.auto_disabled", resource_type="api_client", resource_id=e.api_client_id,
                       actor_type="system", after={"endpoint_id": str(endpoint_id), "reason": reason})
    log.warning("webhook_endpoint_disabled", endpoint_id=str(endpoint_id))


@job("webhooks.deliver")
async def deliver_due(limit: int = 50) -> str:
    rows = await _claim(limit)
    if not rows:
        return "0 sent"
    sent = 0
    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False) as client:
        for d in rows:
            ok, code, error = await _send(client, d)
            await _record(d, ok, code, error)
            sent += ok
            if not ok:
                log.warning("webhook_delivery_failed", delivery_id=str(d.id), status_code=code, error=error)
    return f"{sent}/{len(rows)} sent"
