"""Payment provider webhooks: chargebacks arrive here instead of being typed in by finance (blueprint P6).

POST /v1/webhooks/payments/{gateway}, signed like our own outgoing webhooks:
    X-Flyzenia-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>." + raw body, key PAYMENT_WEBHOOK_SECRET>
Body: {"id": "<event id>", "type": "...", "data": {...}}
  dispute.created  data: {dispute_id, payment_reference, amount, reason_code}
  dispute.closed   data: {dispute_id, outcome: "won" | "lost"}
Each event is processed once (a repeat answers "duplicate"). Events we cannot act on (unknown payment, unknown type)
are recorded as ignored and answered 200, so the provider does not retry them for days; finance sees them in the
dispute list only once they match. Unsigned or stale requests get 401; an unset secret disables the endpoint (404).
"""

import json
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.db import Uow
from app.core.errors import AppError, NotFound, Unauthenticated, Unprocessable
from app.core.logging import get_logger
from app.modules.apidist.webhooks import verify_signature
from app.modules.finance import payments

router = APIRouter(prefix="/v1/webhooks/payments", tags=["webhooks"])
log = get_logger(__name__)


class WebhookAck(BaseModel):
    status: str
    detail: str | None = None


@router.post("/{gateway}", response_model=WebhookAck, summary="Payment provider events (chargebacks)",
             include_in_schema=True)
async def payment_event(gateway: str, request: Request, uow: Uow) -> WebhookAck:
    settings = get_settings()
    secret = settings.payment_webhook_secret
    if secret is None or gateway != settings.payment_gateway:
        raise NotFound("Not found")
    body = await request.body()
    if not verify_signature(secret.get_secret_value(), request.headers.get("x-flyzenia-signature", ""), body):
        raise Unauthenticated("Bad or missing webhook signature")
    try:
        event = json.loads(body)
        event_id, event_type, data = str(event["id"]), str(event["type"]), dict(event.get("data") or {})
    except (ValueError, KeyError, TypeError) as exc:
        raise Unprocessable("Malformed event") from exc
    async with uow.system():
        fresh = (await uow.execute(
            """insert into public.payment_webhook_events (gateway, event_id, event_type, payload)
               values (:g, :e, :t, cast(:p as jsonb)) on conflict (gateway, event_id) do nothing returning id""",
            {"g": gateway, "e": event_id, "t": event_type, "p": body.decode()})).scalar_one_or_none()
    if fresh is None:
        return WebhookAck(status="duplicate")
    try:
        detail = await _handle(uow, gateway, event_type, data)
        outcome = "processed" if detail is None else "ignored"
    except AppError as exc:   # a business rule refused it (amount too high, already open...): keep for finance
        outcome, detail = "failed", exc.detail
    async with uow.system():
        await uow.execute("update public.payment_webhook_events set outcome = :o, detail = :d where id = :id",
                          {"o": outcome, "d": detail, "id": fresh})
    log.info("payment_webhook", gateway=gateway, event_type=event_type, outcome=outcome, detail=detail)
    return WebhookAck(status=outcome, detail=detail)


async def _handle(uow: Uow, gateway: str, event_type: str, data: dict[str, Any]) -> str | None:
    """Returns None when acted on, else why the event was ignored."""
    if event_type == "dispute.created":
        try:
            amount = Decimal(str(data["amount"]))
        except (KeyError, InvalidOperation):
            return "no amount"
        async with uow.system():
            pay = (await uow.execute(
                """select pm.id, pm.booking_id, pm.tenant_id, pm.currency, pm.captured_amount, pm.refunded_amount
                   from public.payments pm where pm.gateway = :g and pm.gateway_reference = :r
                     and pm.method = 'card' and pm.captured_amount > 0 for update""",
                {"g": gateway, "r": str(data.get("payment_reference", ""))})).first()
            if pay is None:
                return "unknown payment"
            await payments.record_dispute(
                uow, pay, amount=amount, reason_code=str(data.get("reason_code") or "unknown")[:40],
                provider_reference=str(data.get("dispute_id") or "")[:100] or None,
                note="Reported by the payment provider", opened_by=None, source="webhook")
        return None
    if event_type == "dispute.closed":
        outcome = data.get("outcome")
        if outcome not in ("won", "lost"):
            return "unknown outcome"
        async with uow.system():
            dispute_id = (await uow.execute(
                "select id from public.payment_disputes where provider_reference = :r and status = 'open'",
                {"r": str(data.get("dispute_id", ""))})).scalar_one_or_none()
        if dispute_id is None:
            return "no open dispute with that reference"
        await payments.close_dispute(uow, dispute_id, outcome, "Closed by the payment provider", resolved_by=None)
        return None
    return "event type not handled"
