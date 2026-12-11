"""Phase 10: marketing integrations & optimisation — metasearch feed with signed deeplinks, master and scoped
switches, clicks and last-click attribution through to conversion cost, campaign links, reports, and
performance-based provider routing with de-duplication (blueprint P7, §11.1).

Seed: "Demo Metasearch" (demo-meta, 2% CPA, 30-day window) is on and switched on for the platform storefront
(localhost) and the demo brand (demo.localhost), with the "winter-sale" campaign and a known dev feed token.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from app.modules.search.offers import CachedOffer
from tests.integration.test_phase1_booking import ADMIN, ADULT, BRAND_ADMIN, SHOPPER, key, pay

pytestmark = pytest.mark.integration

D = Decimal
MARKETING = "marketing@flyzenia.local"
FINANCE = "finance@flyzenia.local"
CHANNEL = "b0000000-0000-0000-0000-000000000001"
FEED_TOKEN = "mkt_demometa_DevOnlyFeedTokenDoNotUseInProduction000001"
PLATFORM = "00000000-0000-0000-0000-000000000001"
DEMO = "00000000-0000-0000-0000-0000000000b1"
DEPART = (datetime.now(UTC).date() + timedelta(days=60)).isoformat()
TRIP = {"origin": "LHR", "destination": "JFK", "departure_date": DEPART, "adults": 1}


async def feed(client, token=FEED_TOKEN, **params):
    return await client.get("/meta/v1/flights", params=TRIP | params, headers={"X-Feed-Token": token} if token else {})


async def click(client, link: str, host: str):
    token = link.rsplit("/r/", 1)[1]
    res = await client.post("/v1/marketing/clicks", headers={"X-Storefront-Host": host},
                            json={"token": token, "visitor_ip": "203.0.113.9", "user_agent": "pytest"})
    assert res.status_code == 200, res.json()
    return res.json()


async def new_channel(client, as_user, **extra) -> dict:
    res = await client.post("/v1/admin/marketing/channels", headers=as_user(MARKETING) | {"Idempotency-Key": key()},
                            json={"code": f"t-{uuid.uuid4().hex[:10]}", "name": "Test channel", "cpa_percent": "5"}
                            | extra)
    assert res.status_code == 201, res.json()
    return res.json()


async def events_for(booking_id: str) -> list:
    async with runtime().db.engine.connect() as conn:
        return (await conn.execute(text(
            "select event_type, cost, amount, campaign_id from public.marketing_attribution_events "
            "where booking_id = :b order by occurred_at"), {"b": booking_id})).all()


# ------------------------------------------------------------------- feed --
async def test_feed_auth_and_offers_with_deeplinks(client):
    assert (await feed(client, token=None)).status_code == 401
    assert (await feed(client, token="mkt_demometa_" + "x" * 40)).status_code == 401
    res = await feed(client)
    assert res.status_code == 200, res.json()
    body = res.json()
    assert body["channel"] == "demo-meta" and body["site"] == "localhost" and body["offers"]
    assert all(o["deeplink"].startswith("http://localhost:3000/r/") for o in body["offers"])
    brand = (await feed(client, site="demo.localhost")).json()
    assert brand["currency"] == "EUR" and brand["offers"][0]["deeplink"].startswith("http://demo.localhost:3000/r/")
    async with runtime().db.engine.connect() as conn:
        tagged = (await conn.execute(text("select marketing_channel_id from public.search_requests where id = :id"),
                                     {"id": body["search_id"]})).scalar_one()
    assert str(tagged) == CHANNEL
    assert (await feed(client, campaign="no-such")).json()["code"] == "unknown_campaign"
    assert (await feed(client, origin="LHR", destination="LHR")).status_code == 422


async def test_master_and_scoped_switches(client, as_user):
    m = as_user(MARKETING)
    ch = await new_channel(client, as_user)
    assert ch["is_enabled"] is False and ch["feed_token_prefix"] is None
    rotated = await client.post(f"/v1/admin/marketing/channels/{ch['id']}/feed-token", headers=m)
    token = rotated.json()["feed_token"]
    assert rotated.json()["channel"]["feed_token_prefix"] == token[:12]

    assert (await feed(client, token=token)).json()["code"] == "channel_disabled"
    await client.put(f"/v1/admin/marketing/channels/{ch['id']}/enabled", headers=m, json={"is_enabled": True})
    assert (await feed(client, token=token)).json()["code"] == "brand_not_enabled"
    scoped = await client.put(f"/v1/admin/marketing/channels/{ch['id']}/scopes", headers=m,
                              json={"scope_type": "tenant", "scope_value": PLATFORM, "is_enabled": True})
    assert scoped.status_code == 200 and scoped.json()["scopes"][0]["label"] == "Flyzenia"
    assert (await feed(client, token=token)).status_code == 200
    assert (await feed(client, token=token, site="demo.localhost")).json()["code"] == "brand_not_enabled"
    await client.put(f"/v1/admin/marketing/channels/{ch['id']}/scopes", headers=m,
                     json={"scope_type": "airport", "scope_value": "jfk", "is_enabled": False})
    assert (await feed(client, token=token)).json()["code"] == "route_excluded"
    assert (await feed(client, token=token, destination="DXB")).status_code == 200

    # rotating invalidates the old token; revoking leaves none
    newer = (await client.post(f"/v1/admin/marketing/channels/{ch['id']}/feed-token", headers=m)).json()
    assert (await feed(client, token=token)).status_code == 401
    assert (await feed(client, token=newer["feed_token"], destination="DXB")).status_code == 200
    await client.delete(f"/v1/admin/marketing/channels/{ch['id']}/feed-token", headers=m)
    assert (await feed(client, token=newer["feed_token"], destination="DXB")).status_code == 401
    logs = (await client.get("/v1/admin/audit-logs", params={"resource_id": ch["id"]},
                             headers=as_user(ADMIN))).json()
    assert {"marketing.channel_enabled", "marketing.scope_set", "marketing.feed_token_rotated"} <= {
        e["action"] for e in logs}


async def test_feed_rate_limit(client, as_user):
    m = as_user(MARKETING)
    ch = await new_channel(client, as_user, feed_requests_per_minute=2)
    token = (await client.post(f"/v1/admin/marketing/channels/{ch['id']}/feed-token", headers=m)).json()["feed_token"]
    await client.put(f"/v1/admin/marketing/channels/{ch['id']}/enabled", headers=m, json={"is_enabled": True})
    await client.put(f"/v1/admin/marketing/channels/{ch['id']}/scopes", headers=m,
                     json={"scope_type": "tenant", "scope_value": PLATFORM, "is_enabled": True})
    codes = [(await feed(client, token=token)).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


# ------------------------------------------------------------ attribution --
async def test_click_attribution_conversion_and_cancellation(client, as_user):
    body = (await feed(client, site="demo.localhost", campaign="winter-sale")).json()
    offer = next(o for o in body["offers"] if o["fare"]["brand"] == "Saver")

    # links only count on their own brand, and can't be altered
    assert (await click(client, offer["deeplink"], "localhost")) == {
        "recorded": False, "click_id": None, "attribution": None, "max_age_seconds": 0, "redirect": "/",
        "currency": None}
    assert (await click(client, offer["deeplink"][:-3] + "abc", "demo.localhost"))["recorded"] is False

    c = await click(client, offer["deeplink"], "demo.localhost")
    assert c["recorded"] and c["redirect"] == f"/book/{offer['id']}" and c["max_age_seconds"] == 30 * 86400
    assert c["currency"] == "EUR"

    h = as_user(SHOPPER)
    created = await client.post("/v1/bookings", headers=h | {"Idempotency-Key": key(), "X-Attribution":
                                                             c["attribution"]}, json={
        "offer_id": offer["id"], "expected_total": offer["price"]["total_amount"], "passengers": [ADULT],
        "contact": {"email": "ada@example.com"}})
    assert created.status_code == 201, created.json()
    booking_id = created.json()["id"]
    assert (await pay(client, h, booking_id)).status_code == 200
    final = (await client.get(f"/v1/bookings/{booking_id}", headers=h)).json()
    assert final["status"] == "ticketed"

    evs = await events_for(booking_id)
    assert [e.event_type for e in evs] == ["booking", "conversion"]
    total = D(final["total_amount"])
    assert evs[1].cost == (total * D("0.02")).quantize(D("0.01")) and evs[1].amount == total
    assert str(evs[0].campaign_id) == "b0000000-0000-0000-0000-0000000000c1"

    res = await client.post(f"/v1/bookings/{booking_id}/cancel", json={"reason": "changed plans"},
                            headers=h | {"Idempotency-Key": key()})
    assert res.status_code == 200
    assert [e.event_type for e in await events_for(booking_id)] == ["booking", "conversion", "cancellation"]

    report = await client.get("/v1/admin/marketing/report", headers=as_user(MARKETING),
                              params={"group_by": "campaign", "currency": "EUR"})
    row = next(r for r in report.json() if r["key"] == "b0000000-0000-0000-0000-0000000000c1")
    assert row["clicks"] >= 1 and row["bookings"] >= 1 and row["conversions"] >= 1 and D(row["cost"]) > 0
    assert row["label"] == "Demo Metasearch / Winter sale"
    csv = await client.get("/v1/admin/marketing/report", headers=as_user(MARKETING),
                           params={"group_by": "day", "format": "csv"})
    assert csv.status_code == 200 and csv.text.startswith("key,label,clicks")


async def test_unattributed_cases(client, as_user):
    body = (await feed(client, site="demo.localhost")).json()
    offer = next(o for o in body["offers"] if o["fare"]["brand"] == "Saver")
    c = await click(client, offer["deeplink"], "demo.localhost")
    h = as_user(SHOPPER)
    # a forged or foreign cookie is ignored; the booking still goes through
    for attribution in ("nonsense", c["attribution"][:-2] + "xx"):
        created = await client.post("/v1/bookings", headers=h | {"Idempotency-Key": key(),
                                                                 "X-Attribution": attribution}, json={
            "offer_id": offer["id"], "expected_total": offer["price"]["total_amount"], "passengers": [ADULT],
            "contact": {"email": "ada@example.com"}})
        assert created.status_code == 201
        assert await events_for(created.json()["id"]) == []


async def test_master_switch_off_still_redirects(client, as_user):
    m = as_user(MARKETING)
    body = (await feed(client)).json()
    link = body["offers"][0]["deeplink"]
    await client.put(f"/v1/admin/marketing/channels/{CHANNEL}/enabled", headers=m, json={"is_enabled": False})
    try:
        assert (await feed(client)).json()["code"] == "channel_disabled"
        c = await click(client, link, "localhost")
        assert c["recorded"] is False and c["redirect"].startswith("/book/")
    finally:
        await client.put(f"/v1/admin/marketing/channels/{CHANNEL}/enabled", headers=m, json={"is_enabled": True})


async def test_expired_offer_falls_back_to_search(client):
    body = (await feed(client)).json()
    link = body["offers"][0]["deeplink"]
    await runtime().redis.delete(f"offer:{body['offers'][0]['id']}")
    c = await click(client, link, "localhost")
    assert c["recorded"] and c["redirect"].startswith("/flights?origin=LHR&destination=JFK&departure_date=")


async def test_campaign_links_and_permissions(client, as_user):
    m = as_user(MARKETING)
    ch = (await client.get(f"/v1/admin/marketing/channels/{CHANNEL}", headers=m)).json()
    campaign = ch["campaigns"][0]["id"]
    link = await client.post(f"/v1/admin/marketing/channels/{CHANNEL}/links", headers=m,
                             json={"tenant_id": DEMO, "campaign_id": campaign, "path": "/trips"})
    assert link.status_code == 200 and link.json()["url"].startswith("http://demo.localhost:3000/r/")
    assert (await click(client, link.json()["url"], "demo.localhost"))["redirect"] == "/trips"
    search_link = (await client.post(f"/v1/admin/marketing/channels/{CHANNEL}/links", headers=m, json={
        "tenant_id": PLATFORM, "origin": "LHR", "destination": "DXB", "departure_date": DEPART})).json()
    assert (await click(client, search_link["url"], "localhost"))["redirect"].startswith(
        "/flights?origin=LHR&destination=DXB")
    other = await new_channel(client, as_user)
    res = await client.post(f"/v1/admin/marketing/channels/{other['id']}/links", headers=m,
                            json={"tenant_id": DEMO})
    assert res.json()["code"] == "brand_not_enabled"

    # paused campaign: clicks still count for the channel, without the campaign
    await client.patch(f"/v1/admin/marketing/channels/{CHANNEL}/campaigns/{campaign}", headers=m,
                       json={"is_active": False})
    try:
        assert (await feed(client, campaign="winter-sale")).json()["code"] == "unknown_campaign"
        assert (await click(client, link.json()["url"], "demo.localhost"))["recorded"] is True
    finally:
        await client.patch(f"/v1/admin/marketing/channels/{CHANNEL}/campaigns/{campaign}", headers=m,
                           json={"is_active": True})

    assert (await client.get("/v1/admin/marketing/channels", headers=as_user(BRAND_ADMIN))).status_code == 403
    assert (await client.get("/v1/admin/marketing/channels", headers=as_user(FINANCE))).status_code == 403
    assert (await client.get("/v1/admin/marketing/report", headers=as_user(FINANCE))).status_code == 200
    assert (await client.get("/v1/admin/marketing/report", headers=as_user(BRAND_ADMIN))).status_code == 403
    assert (await client.get("/v1/admin/marketing/events", headers=m)).json()
    brands = {b["domain"] for b in (await client.get("/v1/admin/marketing/brands", headers=m)).json()}
    assert {"localhost", "demo.localhost"} <= brands


# ------------------------------------------------------ performance routing --
@pytest.fixture
async def second_provider():
    """A second mock provider, preferred by priority (5 < 10), on the b2c channel. Mock offers depend only on the
    search, so both providers return identical itineraries."""
    pid = uuid.uuid4()
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("insert into public.flight_api_providers (id, code, name, adapter, is_enabled) "
                                "values (:id, 'mock_two', 'Mock Two', 'mock', true)"), {"id": pid})
        await conn.execute(text("insert into public.provider_channel_settings "
                                "(provider_id, scope_type, scope_value, is_enabled, priority) "
                                "values (:id, 'channel', 'b2c', true, 5)"), {"id": pid})
    try:
        yield pid
    finally:
        async with runtime().db.engine.begin() as conn:
            await conn.execute(text("update public.provider_routing_settings set mode = 'priority'"))
            await conn.execute(text("delete from public.flight_api_providers where id = :id"), {"id": pid})
        await runtime().redis.delete("cb:mock_two:open", "cb:mock_two:failures")


async def _providers_of(res: dict) -> set[UUID]:
    found = set()
    for o in res["offers"]:
        raw = await runtime().redis.get(f"offer:{o['id']}")
        found.add(CachedOffer.from_json(str(raw)).provider_id)
    return found


async def test_dedupe_and_performance_routing(client, as_user, second_provider):
    admin = as_user(ADMIN)
    host = {"X-Storefront-Host": "localhost"}
    res = (await client.post("/v1/flights/search", json=TRIP, headers=host)).json()
    assert res["providers_queried"] == 2 and len(res["offers"]) == 6, "identical itineraries shown once"
    assert await _providers_of(res) == {second_provider}, "ties go to the preferred provider"

    # mock_two starts failing: 30 technical failures in the window
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text(
            "insert into public.provider_health_logs (provider_id, operation, success, latency_ms, error_code) "
            "select :id, 'search', false, 900, 'supplier_unavailable' from generate_series(1, 30)"),
            {"id": second_provider})
    perf = await client.put("/v1/admin/providers/performance/mode", headers=admin, json={"mode": "performance"})
    assert perf.status_code == 200, perf.json()
    score = next(s for s in perf.json()["scores"] if s["provider_id"] == str(second_provider))
    assert score["status"] == "paused" and D(score["success_rate"]) < D("0.5")

    res = (await client.post("/v1/flights/search", json=TRIP, headers=host)).json()
    assert res["providers_queried"] == 1 and len(res["offers"]) == 6
    assert await _providers_of(res) == {UUID("20000000-0000-0000-0000-000000000001")}

    # priority mode: scores are informational only
    await client.put("/v1/admin/providers/performance/mode", headers=admin, json={"mode": "priority"})
    res = (await client.post("/v1/flights/search", json=TRIP, headers=host)).json()
    assert res["providers_queried"] == 2
    got = (await client.get("/v1/admin/providers/performance", headers=as_user(BRAND_ADMIN)))
    assert got.status_code == 403
    assert (await client.post("/v1/admin/providers/performance/refresh", headers=admin)).status_code == 200
