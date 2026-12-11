"""Phase 9: API distribution — client registration, keys and scopes, address allowlists, rate limits and quotas,
search → book → pay → ticket through /api/v1, signed webhooks with retries, usage billing, public OpenAPI
(blueprint §4.6, §12).

Seed: Skyline (agency, GBP) has the "Skyline Booking API" client on API Basic with a known development key.
"""

import json
import threading
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from app.modules.apidist.webhooks import verify_signature
from tests.integration.test_phase3_agency import ADULT, SKY_AGENT, SKY_OWNER, SKY_SETTINGS, SKYLINE, key

pytestmark = pytest.mark.integration

D = Decimal
B2B = "b2b@flyzenia.local"
FINANCE = "finance@flyzenia.local"
SEED_CLIENT = "a0000000-0000-0000-0000-0000000000a1"
DEV_KEY = "fz_live_skyline1_DevOnlyKeyDoNotUseInProduction00000001"
NORTHWIND = "30000000-0000-0000-0000-000000000003"      # corporate partner
DEPART = (datetime.now(UTC).date() + timedelta(days=50)).isoformat()
ALL_SCOPES = ["search", "bookings.read", "bookings.write", "bookings.cancel"]


def api(k: str, **extra: str) -> dict[str, str]:
    return {"X-API-Key": k, **extra}


@pytest.fixture(autouse=True)
async def skyline_pays_on_account(client, as_user):
    res = await client.put(f"/v1/admin/partners/{SKYLINE}/settings", headers=as_user(B2B), json=SKY_SETTINGS)
    assert res.status_code == 200, res.json()


async def new_client(client, as_user, plan="api-basic", **extra) -> dict:
    res = await client.post("/v1/admin/api-clients", headers=as_user(B2B) | {"Idempotency-Key": key()},
                            json={"partner_id": SKYLINE, "name": f"Shop {uuid.uuid4().hex[:8]}",
                                  "contact_email": "dev@shop.test", "plan_code": plan} | extra)
    assert res.status_code == 201, res.json()
    return res.json()


async def new_key(client, as_user, client_id, scopes=None, who=SKY_OWNER) -> str:
    res = await client.post(f"/v1/api-clients/{client_id}/keys", headers=as_user(who),
                            json={"name": "Integration", "scopes": scopes or ALL_SCOPES})
    assert res.status_code == 201, res.json()
    assert res.headers["cache-control"] == "no-store"
    return res.json()["key"]


async def search(client, k, **extra):
    return await client.post("/api/v1/flights/search", headers=api(k),
                             json={"origin": "LHR", "destination": "DXB", "departure_date": DEPART, "adults": 1}
                             | extra)


def saver(result: dict) -> dict:
    return next(o for o in result["offers"] if o["fare"]["brand"] == "Saver")


async def book(client, k, offer, reference=None, idem=None):
    return await client.post("/api/v1/bookings", headers=api(k, **{"Idempotency-Key": idem or key()}), json={
        "offer_id": offer["id"], "expected_total": offer["price"]["total_amount"], "passengers": [ADULT],
        "contact": {"email": "traveller@shop.test"}, "client_reference": reference})


# ------------------------------------------------------------------- access --
async def test_registration_keys_scopes_and_access(client, as_user):
    c = await new_client(client, as_user)
    cid = c["id"]
    assert c["status"] == "active" and c["subscription"]["plan_code"] == "api-basic" and c["keys"] == []
    assert c["partner_name"] == "Skyline Travel"

    # Only agencies and wholesalers; only platform staff register clients.
    res = await client.post("/v1/admin/api-clients", headers=as_user(B2B) | {"Idempotency-Key": key()},
                            json={"partner_id": NORTHWIND, "name": "Corp", "contact_email": "a@b.test",
                                  "plan_code": "api-basic"})
    assert res.json()["code"] == "partner_type"
    res = await client.post("/v1/admin/api-clients", headers=as_user(SKY_OWNER) | {"Idempotency-Key": key()},
                            json={"partner_id": SKYLINE, "name": "Mine", "contact_email": "a@b.test",
                                  "plan_code": "api-basic"})
    assert res.status_code == 403

    # The partner's owner manages it; a travel agent of the same partner does not see it.
    assert (await client.get(f"/v1/api-clients/{cid}", headers=as_user(SKY_OWNER))).status_code == 200
    assert (await client.get(f"/v1/api-clients/{cid}", headers=as_user(SKY_AGENT))).status_code == 404
    mine = await client.get("/v1/partner/api-clients", headers=as_user(SKY_OWNER))
    assert {x["id"] for x in mine.json()} >= {cid, SEED_CLIENT}

    # A search-only key: shown once, stored as a hash; the contact is told.
    k = await new_key(client, as_user, cid, ["search"])
    detail = (await client.get(f"/v1/api-clients/{cid}", headers=as_user(SKY_OWNER))).json()
    assert [(x["prefix"], x["status"], x["scopes"]) for x in detail["keys"]] == [(k[:16], "active", ["search"])]
    assert k not in json.dumps(detail)
    async with runtime().db.engine.connect() as conn:
        stored = (await conn.execute(text("select key_hash from public.api_keys where prefix = :p"),
                                     {"p": k[:16]})).scalar_one()
        mail = (await conn.execute(text("select template from public.notifications_outbox where recipient = "
                                        "'dev@shop.test' and payload->>'prefix' = :p"), {"p": k[:16]})).scalar()
    assert stored != k and len(stored) == 64 and mail == "api_key_created"

    me = await client.get("/api/v1/me", headers=api(k))
    assert me.status_code == 200, me.json()
    assert me.json()["scopes"] == ["search"] and me.json()["currency"] == "GBP"
    assert me.headers["x-ratelimit-limit"] == "60"
    res = await client.get(f"/api/v1/bookings/{uuid.uuid4()}", headers=api(k))
    assert res.status_code == 403 and res.json()["code"] == "insufficient_scope"

    # Bad keys, user sessions and API keys in the wrong place are all refused.
    for bad in ("nonsense", k[:-1] + ("A" if k[-1] != "A" else "B"), DEV_KEY + "x"):
        res = await client.get("/api/v1/me", headers=api(bad))
        assert res.status_code == 401 and res.json()["code"] == "invalid_api_key"
    assert (await client.get("/api/v1/me", headers=as_user(SKY_OWNER))).status_code == 401
    assert (await client.get("/v1/me", headers=api(k))).status_code == 401

    # Address allowlist (the test client connects from 127.0.0.1).
    res = await client.patch(f"/v1/api-clients/{cid}", headers=as_user(SKY_OWNER),
                             json={"allowed_ips": ["203.0.113.0/24"]})
    assert res.json()["allowed_ips"] == ["203.0.113.0/24"]
    assert (await client.get("/api/v1/me", headers=api(k))).json()["code"] == "ip_not_allowed"
    await client.patch(f"/v1/api-clients/{cid}", headers=as_user(SKY_OWNER), json={"allowed_ips": ["127.0.0.1"]})
    assert (await client.get("/api/v1/me", headers=api(k))).status_code == 200

    # Suspension (staff only) stops every key; reactivation restores them.
    assert (await client.post(f"/v1/admin/api-clients/{cid}/suspend", headers=as_user(SKY_OWNER),
                              json={"reason": "test"})).status_code == 403
    res = await client.post(f"/v1/admin/api-clients/{cid}/suspend", headers=as_user(B2B), json={"reason": "abuse"})
    assert res.json()["status"] == "suspended"
    assert (await client.get("/api/v1/me", headers=api(k))).json()["code"] == "client_suspended"
    await client.post(f"/v1/admin/api-clients/{cid}/reactivate", headers=as_user(B2B))
    assert (await client.get("/api/v1/me", headers=api(k))).status_code == 200

    # Revoking a key works at once.
    key_id = detail["keys"][0]["id"]
    res = await client.post(f"/v1/api-clients/{cid}/keys/{key_id}/revoke", headers=as_user(SKY_OWNER))
    assert res.json()["status"] == "revoked"
    assert (await client.get("/api/v1/me", headers=api(k))).status_code == 401

    # Plan change from today.
    res = await client.put(f"/v1/admin/api-clients/{cid}/subscription", headers=as_user(B2B),
                           json={"plan_code": "api-pro"})
    assert res.json()["plan_code"] == "api-pro" and res.json()["requests_per_minute"] == 600


# ------------------------------------------------------------ limits/quotas --
async def test_rate_limit_and_daily_search_quota(client, as_user):
    code = f"tiny-{uuid.uuid4().hex[:6]}"
    res = await client.post("/v1/admin/api-plans", headers=as_user(B2B), json={
        "code": code, "name": "Tiny", "currency": "GBP", "monthly_fee": "0", "requests_per_minute": 3,
        "searches_per_day": 1})
    assert res.status_code == 201, res.json()
    c = await new_client(client, as_user, plan=code)
    k = await new_key(client, as_user, c["id"])

    statuses = []
    for _ in range(8):
        res = await client.get("/api/v1/me", headers=api(k))
        statuses.append(res.status_code)
        if res.status_code == 429:
            break
    assert statuses[-1] == 429, statuses
    assert res.json()["code"] == "rate_limited" and int(res.headers["retry-after"]) >= 1
    assert res.headers["x-ratelimit-remaining"] == "0" and res.headers["x-ratelimit-limit"] == "3"

    # A plan without per-minute pressure but one search a day.
    code2 = f"onesearch-{uuid.uuid4().hex[:6]}"
    await client.post("/v1/admin/api-plans", headers=as_user(B2B), json={
        "code": code2, "name": "One search", "currency": "GBP", "monthly_fee": "0", "requests_per_minute": 100,
        "searches_per_day": 1})
    await client.put(f"/v1/admin/api-clients/{c['id']}/subscription", headers=as_user(B2B), json={"plan_code": code2})
    c2 = await new_client(client, as_user, plan=code2)
    k2 = await new_key(client, as_user, c2["id"])
    assert (await search(client, k2)).status_code == 200
    res = await search(client, k2)
    assert res.status_code == 429 and res.json()["code"] == "search_quota_exceeded"

    usage = (await client.get(f"/v1/api-clients/{c2['id']}", headers=as_user(SKY_OWNER))).json()["usage"]
    assert usage[0]["searches"] == 2 and usage[0]["rejected"] == 1 and usage[0]["requests"] == 2


# ----------------------------------------------------------- book & hooks --
class Receiver:
    """A local webhook endpoint that records what it receives."""

    def __init__(self, status: int = 200) -> None:
        received = self.received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                received.append((dict(self.headers), body))
                self.send_response(status)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/hook"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def events(self, secret: str) -> list[dict]:
        out = []
        for headers, body in self.received:
            assert verify_signature(secret, headers["Flyzenia-Signature"], body), "bad signature"
            event = json.loads(body)
            assert headers["Flyzenia-Event"] == event["type"]
            out.append(event)
        return out


async def test_search_book_pay_ticket_cancel_with_signed_webhooks(client, as_user):
    c = await new_client(client, as_user)
    cid = c["id"]
    k = await new_key(client, as_user, cid)
    hook = Receiver()
    try:
        res = await client.post(f"/v1/api-clients/{cid}/webhooks", headers=as_user(SKY_OWNER), json={
            "url": hook.url, "events": ["booking.confirmed", "booking.ticketed", "booking.cancelled"]})
        assert res.status_code == 201, res.json()
        secret = res.json()["secret"]
        assert secret.startswith("whsec_")

        result = (await search(client, k)).json()
        assert result["currency"] == "GBP" and result["offers"]
        offer = saver(result)

        wrong = dict(offer, price=dict(offer["price"], total_amount=str(D(offer["price"]["total_amount"]) + 1)))
        res = await book(client, k, wrong)
        assert res.status_code == 409 and res.json()["code"] == "price_changed"

        idem = key()
        res = await book(client, k, offer, reference="SHOP-1001", idem=idem)
        assert res.status_code == 201, res.json()
        b = res.json()
        assert b["status"] == "pending_payment" and b["client_reference"] == "SHOP-1001" and b["can_pay"]
        replay = await book(client, k, offer, reference="SHOP-1001", idem=idem)
        assert replay.json()["id"] == b["id"] and replay.headers["idempotent-replayed"] == "true"

        # Attribution: API channel, Skyline's booking, the client's house customer, no user.
        async with runtime().db.engine.connect() as conn:
            row = (await conn.execute(text(
                """select b.sales_channel::text as channel, b.partner_id, b.api_client_id, b.booked_by_user_id,
                          c.full_name from public.bookings b join public.customers c on c.id = b.customer_id
                   where b.id = :id"""), {"id": b["id"]})).one()
            actor = (await conn.execute(text(
                "select actor_type, actor_api_client_id from public.audit_logs where action = 'booking.created' "
                "and resource_id = :id"), {"id": b["id"]})).one()
        assert (row.channel, str(row.partner_id), str(row.api_client_id), row.booked_by_user_id) == \
            ("api", SKYLINE, cid, None)
        assert row.full_name == f"API: {c['name']}"
        assert (actor.actor_type, str(actor.actor_api_client_id)) == ("api_client", cid)

        # Another client of the same partner cannot see it.
        other = await new_key(client, as_user, (await new_client(client, as_user))["id"])
        assert (await client.get(f"/api/v1/bookings/{b['id']}", headers=api(other))).status_code == 404

        # Pay on credit: fulfilment runs (inline in tests) and webhooks are sent.
        res = await client.post(f"/api/v1/bookings/{b['id']}/payments", headers=api(k, **{"Idempotency-Key": key()}),
                                json={"method": "credit"})
        assert res.status_code == 200, res.json()
        b = (await client.get(f"/api/v1/bookings/{b['id']}", headers=api(k))).json()
        assert b["status"] == "ticketed" and b["passengers"][0]["ticket_number"]
        assert b["payments"][0]["method"] == "credit"
        events = hook.events(secret)
        assert [e["type"] for e in events] == ["booking.confirmed", "booking.ticketed"]
        assert events[1]["data"]["reference"] == b["reference"] and events[1]["data"]["client_reference"] == "SHOP-1001"

        listed = await client.get("/api/v1/bookings", headers=api(k), params={"client_reference": "SHOP-1001"})
        assert [x["id"] for x in listed.json()] == [b["id"]]

        res = await client.post(f"/api/v1/bookings/{b['id']}/cancel", headers=api(k, **{"Idempotency-Key": key()}),
                                json={"reason": "traveller changed plans"})
        assert res.status_code == 200, res.json()
        assert res.json()["status"] in ("cancel_requested", "cancelled")
        assert [e["type"] for e in hook.events(secret)][-1] == "booking.cancelled"

        res = await client.get(f"/v1/api-clients/{cid}/deliveries", headers=as_user(SKY_OWNER))
        assert {(d["event_type"], d["status"]) for d in res.json()} == \
            {("booking.confirmed", "delivered"), ("booking.ticketed", "delivered"), ("booking.cancelled", "delivered")}
    finally:
        hook.server.shutdown()


async def test_webhook_failures_retry_and_redelivery(client, as_user):
    c = await new_client(client, as_user)
    cid = c["id"]
    hook = Receiver(status=500)
    try:
        res = await client.post(f"/v1/api-clients/{cid}/webhooks", headers=as_user(SKY_OWNER),
                                json={"url": hook.url, "events": ["booking.ticketed"]})
        ep = res.json()
        res = await client.post(f"/v1/api-clients/{cid}/webhooks/{ep['id']}/test", headers=as_user(SKY_OWNER))
        assert res.status_code == 200
        d = (await client.get(f"/v1/api-clients/{cid}/deliveries", headers=as_user(SKY_OWNER))).json()[0]
        assert (d["event_type"], d["status"], d["attempts"], d["last_status_code"]) == ("ping", "pending", 1, 500)
        assert datetime.fromisoformat(d["next_attempt_at"]) > datetime.now(UTC) + timedelta(seconds=30)
        assert json.loads(hook.received[0][1])["type"] == "ping"

        # Rotating the secret signs later deliveries with the new one; redelivery starts again now.
        new_secret = (await client.post(f"/v1/api-clients/{cid}/webhooks/{ep['id']}/rotate-secret",
                                        headers=as_user(SKY_OWNER))).json()["secret"]
        assert new_secret != ep["secret"]
        hook.received.clear()
        res = await client.post(f"/v1/api-clients/{cid}/deliveries/{d['id']}/retry", headers=as_user(SKY_OWNER))
        assert (res.json()["status"], res.json()["attempts"]) == ("pending", 0)   # sent right after the response
        assert hook.events(new_secret)[0]["type"] == "ping"

        # After the last attempt a delivery is marked failed.
        async with runtime().db.engine.begin() as conn:
            await conn.execute(text("update public.webhook_deliveries set attempts = 7, next_attempt_at = now() "
                                    "where id = :id"), {"id": d["id"]})
        from app.modules.apidist.webhooks import deliver_due
        await deliver_due()
        d = (await client.get(f"/v1/api-clients/{cid}/deliveries", headers=as_user(SKY_OWNER),
                              params={"status": "failed"})).json()[0]
        assert d["attempts"] == 8 and d["status"] == "failed"

        # Endpoint rules.
        res = await client.post(f"/v1/api-clients/{cid}/webhooks", headers=as_user(SKY_OWNER),
                                json={"url": "ftp://x.test/hook", "events": ["booking.ticketed"]})
        assert res.status_code == 422
        res = await client.patch(f"/v1/api-clients/{cid}/webhooks/{ep['id']}", headers=as_user(SKY_OWNER),
                                 json={"status": "disabled"})
        assert res.json()["status"] == "disabled"
        assert (await client.get(f"/v1/api-clients/{cid}/webhooks", headers=as_user(SKY_AGENT))).status_code == 404
        res = await client.delete(f"/v1/api-clients/{cid}/webhooks/{ep['id']}", headers=as_user(SKY_OWNER))
        assert res.status_code == 204
    finally:
        hook.server.shutdown()


# -------------------------------------------------------------------- bills --
async def test_monthly_api_bill_ledger_and_payment(client, as_user):
    c = await new_client(client, as_user)
    cid = c["id"]
    first = (date.today().replace(day=1) - timedelta(days=1)).replace(day=1)
    last = date.today().replace(day=1) - timedelta(days=1)
    month = f"{first:%Y-%m}"
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("update public.api_subscriptions set starts_on = :f where api_client_id = :c"),
                           {"f": first - timedelta(days=40), "c": cid})
        await conn.execute(text("insert into public.api_usage_daily (api_client_id, day, requests, searches) "
                                "values (:c, :d1, 9000, 100), (:c, :d2, 4000, 50)"),
                           {"c": cid, "d1": first, "d2": last})

    assert (await client.post("/v1/admin/api-bills/run", headers=as_user(SKY_OWNER),
                              json={"month": month})).status_code == 403
    res = await client.post("/v1/admin/api-bills/run", headers=as_user(FINANCE),
                            json={"month": f"{date.today():%Y-%m}"})
    assert res.json()["code"] == "month_not_ended"
    res = await client.post("/v1/admin/api-bills/run", headers=as_user(FINANCE),
                            json={"month": month, "api_client_id": cid})
    assert res.status_code == 200, res.json()
    [bill] = res.json()
    # API Basic: 99 GBP, 10,000 requests included, 2.00 per 1,000 beyond.
    assert bill["bill_number"].startswith("API-") and bill["currency"] == "GBP"
    assert (D(bill["subscription_fee"]), bill["requests"], bill["billable_requests"], D(bill["request_fees"])) == \
        (D("99.00"), 13000, 3000, D("6.00"))
    assert D(bill["total"]) == D("105.00") and bill["status"] == "open"
    # Billing the month again adds nothing.
    again = await client.post("/v1/admin/api-bills/run", headers=as_user(FINANCE),
                              json={"month": month, "api_client_id": cid})
    assert again.json() == []

    mine = await client.get(f"/v1/api-clients/{cid}/bills", headers=as_user(SKY_OWNER))
    assert [b["bill_number"] for b in mine.json()] == [bill["bill_number"]]
    csv = await client.get(f"/v1/api-clients/{cid}/bills", headers=as_user(SKY_OWNER), params={"format": "csv"})
    assert csv.text.splitlines()[0].startswith("id,bill_number") and bill["bill_number"] in csv.text

    run = (await client.post("/v1/admin/reconciliation/runs", headers=as_user(FINANCE))).json()
    assert run["status"] == "ok", run
    res = await client.post(f"/v1/admin/api-bills/{bill['id']}/paid", headers=as_user(FINANCE),
                            json={"reference": "BACS 4471"})
    assert res.json()["status"] == "paid"
    res = await client.post(f"/v1/admin/api-bills/{bill['id']}/paid", headers=as_user(FINANCE),
                            json={"reference": "BACS 4471"})
    assert res.json()["code"] == "bill_paid"
    run = (await client.post("/v1/admin/reconciliation/runs", headers=as_user(FINANCE))).json()
    assert run["status"] == "ok", run

    async with runtime().db.engine.begin() as conn:
        with pytest.raises(Exception, match="append-only"):
            await conn.execute(text("delete from public.api_bills where id = :id"), {"id": bill["id"]})


# --------------------------------------------------------------------- docs --
async def test_public_openapi_and_docs(client):
    public = (await client.get("/api/v1/openapi.json")).json()
    assert public["info"]["title"] == "Flyzenia Distribution API"
    assert set(public["paths"]) == {"/api/v1/me", "/api/v1/flights/search", "/api/v1/flights/offers/{offer_id}",
                                    "/api/v1/bookings", "/api/v1/bookings/{booking_id}",
                                    "/api/v1/bookings/{booking_id}/payments", "/api/v1/bookings/{booking_id}/cancel"}
    assert public["components"]["securitySchemes"]["ApiKey"]["name"] == "X-API-Key"
    console = (await client.get("/openapi.json")).json()
    assert not [p for p in console["paths"] if p.startswith("/api/")]
    docs = await client.get("/api/docs")
    assert docs.status_code == 200 and "swagger" in docs.text.lower()
    res = await client.get("/api/v1/me", headers=api(DEV_KEY))
    assert res.status_code == 200 and res.json()["client_name"] == "Skyline Booking API"
