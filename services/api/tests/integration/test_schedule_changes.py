"""Airline schedule changes end to end: a signed supplier webhook, the customer accepting, the itinerary updated."""

import hashlib
import hmac
import json
import time
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from app.suppliers.mock import MOCK_WEBHOOK_SECRET
from tests.integration.test_phase1_booking import ADMIN, CUSTOMER, book_and_pay

pytestmark = pytest.mark.integration


def signed(body: dict, secret: str = MOCK_WEBHOOK_SECRET, ts: int | None = None) -> tuple[bytes, dict]:
    raw = json.dumps(body).encode()
    t = ts or int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
    return raw, {"X-Mock-Signature": f"t={t},v1={sig}", "Content-Type": "application/json"}


async def offer_ref(booking_id: str) -> str:
    async with runtime().db.engine.connect() as conn:
        return (await conn.execute(text("select supplier_offer_ref from public.bookings where id = :id"),
                                   {"id": booking_id})).scalar_one()


def change_event(pnr: str, ref: str, shift: int = 95, journey: int = 0, event_id: str | None = None) -> dict:
    return {"id": event_id or f"evt_{uuid.uuid4().hex[:8]}", "type": "order.airline_initiated_change_detected",
            "data": {"object": {"order_ref": pnr, "offer_ref": ref, "journey": journey, "shift_minutes": shift}}}


async def post_event(client, body: dict, **kw):
    raw, headers = signed(body, **kw)
    return await client.post("/v1/webhooks/suppliers/mock", content=raw, headers=headers)


async def test_schedule_change_webhook_accept_and_itinerary(client, as_user):
    h = as_user(CUSTOMER)
    booking = await book_and_pay(client, h)
    assert booking["status"] == "ticketed"
    ref, pnr = await offer_ref(booking["id"]), booking["supplier_reference"]
    old_departure = datetime.fromisoformat(booking["items"][0]["departure_at"])

    event = change_event(pnr, ref, shift=95)
    res = await post_event(client, event)
    assert res.status_code == 200 and res.json()["status"] == "processed", res.json()
    assert (await post_event(client, event)).json()["status"] == "duplicate"

    detail = (await client.get(f"/v1/bookings/{booking['id']}", headers=h)).json()
    [change] = detail["schedule_changes"]
    assert change["status"] == "pending" and change["can_accept"]
    assert datetime.fromisoformat(change["removed"][0]["departure_at"]) == old_departure
    assert datetime.fromisoformat(change["added"][0]["departure_at"]) == old_departure + timedelta(minutes=95)

    async with runtime().db.engine.connect() as conn:
        mail = (await conn.execute(text(
            "select payload from public.notifications_outbox where template = 'schedule_change' and dedupe_key = :k"),
            {"k": f"schedule_change:{change['id']}"})).scalar_one()
    assert mail["reference"] == booking["reference"] and "Was:" not in mail["was"]

    queue = (await client.get("/v1/admin/schedule-changes", headers=as_user(ADMIN))).json()
    assert change["id"] in {r["id"] for r in queue}

    accepted = await client.post(f"/v1/bookings/{booking['id']}/schedule-changes/{change['id']}/accept", headers=h)
    assert accepted.status_code == 200, accepted.json()
    after = accepted.json()
    assert after["schedule_changes"][0]["status"] == "accepted" and not after["schedule_changes"][0]["can_accept"]
    assert datetime.fromisoformat(after["items"][0]["departure_at"]) == old_departure + timedelta(minutes=95)
    seg = after["items"][0]["segments"][0]
    assert datetime.fromisoformat(seg["departure_at"]) == old_departure + timedelta(minutes=95)

    again = await client.post(f"/v1/bookings/{booking['id']}/schedule-changes/{change['id']}/accept", headers=h)
    assert again.status_code == 409

    # Staff re-sync finds nothing new; the queue no longer lists it as pending.
    sync = await client.post(f"/v1/admin/bookings/{booking['id']}/schedule-changes/sync", headers=as_user(ADMIN))
    assert sync.status_code == 200 and sync.json() == {"new_changes": 0}
    queue = (await client.get("/v1/admin/schedule-changes", headers=as_user(ADMIN))).json()
    assert change["id"] not in {r["id"] for r in queue}
    all_changes = (await client.get("/v1/admin/schedule-changes?status=all", headers=as_user(ADMIN))).json()
    assert change["id"] in {r["id"] for r in all_changes}


async def test_webhook_rejects_bad_signatures_and_ignores_unknown_orders(client, as_user):
    booking = await book_and_pay(client, as_user(CUSTOMER))
    ref = await offer_ref(booking["id"])

    raw, headers = signed(change_event(booking["supplier_reference"], ref), secret="wrong")
    assert (await client.post("/v1/webhooks/suppliers/mock", content=raw, headers=headers)).status_code == 401
    stale = await post_event(client, change_event(booking["supplier_reference"], ref), ts=int(time.time()) - 3600)
    assert stale.status_code == 401
    unsigned = await client.post("/v1/webhooks/suppliers/mock", content=b"{}")
    assert unsigned.status_code == 401
    assert (await client.post("/v1/webhooks/suppliers/nope", content=b"{}")).status_code == 404

    res = await post_event(client, change_event("NOSUCH", ref))
    assert res.status_code == 200 and res.json() == {"status": "ignored", "detail": "no booking for this order"}


async def test_only_the_booker_or_staff_can_accept(client, as_user):
    booking = await book_and_pay(client, as_user(CUSTOMER))
    ref = await offer_ref(booking["id"])
    await post_event(client, change_event(booking["supplier_reference"], ref, shift=-30))
    change = (await client.get(f"/v1/bookings/{booking['id']}",
                               headers=as_user(CUSTOMER))).json()["schedule_changes"][0]
    other = await client.post(f"/v1/bookings/{booking['id']}/schedule-changes/{change['id']}/accept",
                              headers=as_user("shopper@demo.local"))
    assert other.status_code in (403, 404)
    staff = await client.post(f"/v1/bookings/{booking['id']}/schedule-changes/{change['id']}/accept",
                              headers=as_user(ADMIN))
    assert staff.status_code == 200 and staff.json()["schedule_changes"][0]["status"] == "accepted"
