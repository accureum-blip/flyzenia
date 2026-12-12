"""End-to-end booking lifecycle against the local stack (mock supplier + mock PSP)."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.jobs import run_job
from app.core.runtime import runtime

pytestmark = pytest.mark.integration

CUSTOMER = "customer@flyzenia.local"
SHOPPER = "shopper@demo.local"
ADMIN = "admin@flyzenia.local"
BRAND_ADMIN = "brandadmin@demo.local"
MOCK_PROVIDER = "20000000-0000-0000-0000-000000000001"
DEPART = (datetime.now(UTC).date() + timedelta(days=45)).isoformat()
ADULT = {"passenger_type": "adult", "given_name": "Ada", "family_name": "Lovelace", "date_of_birth": "1985-12-10",
         "gender": "female", "document_type": "passport", "document_number": "X1234567",
         "document_expiry": "2033-01-01", "document_country": "GB", "nationality": "GB"}


def key() -> str:
    return f"test-{uuid.uuid4()}"


async def search(client, headers, **criteria):
    body = {"origin": "LHR", "destination": "JFK", "departure_date": DEPART, "adults": 1, **criteria}
    res = await client.post("/v1/flights/search", json=body, headers=headers)
    assert res.status_code == 200, res.json()
    return res.json()


def pick(offers, brand="Saver"):
    return next(o for o in offers if o["fare"]["brand"] == brand)


async def create_booking(client, headers, offer, passengers=None, expected=None):
    return await client.post("/v1/bookings", headers={**headers, "Idempotency-Key": key()}, json={
        "offer_id": offer["id"], "expected_total": expected or offer["price"]["total_amount"],
        "passengers": passengers or [ADULT], "contact": {"email": "ada@example.com", "phone": "+44 20 7946 0000"}})


async def pay(client, headers, booking_id, token="tok_visa"):
    return await client.post(f"/v1/bookings/{booking_id}/payments", json={"payment_token": token},
                             headers={**headers, "Idempotency-Key": key()})


async def book_and_pay(client, headers, brand="Saver", passengers=None, **criteria):
    offer = pick((await search(client, headers, **criteria))["offers"], brand)
    created = await create_booking(client, headers, offer, passengers)
    assert created.status_code == 201, created.json()
    paid = await pay(client, headers, created.json()["id"])
    assert paid.status_code == 200, paid.json()
    return (await client.get(f"/v1/bookings/{created.json()['id']}", headers=headers)).json()


async def ledger_for(booking_id):
    async with runtime().db.engine.connect() as conn:
        rows = (await conn.execute(text(
            """select t.kind, a.code, e.amount from public.ledger_entries e
               join public.ledger_transactions t on t.id = e.transaction_id
               join public.ledger_accounts a on a.id = e.account_id
               where t.booking_id = :b order by e.id"""), {"b": booking_id})).all()
    return rows


def balance(rows, code):
    return sum((r.amount for r in rows if r.code == code), Decimal(0))


# ------------------------------------------------------------------ search
async def test_anonymous_search_is_priced_per_storefront(client):
    direct = await search(client, {"X-Storefront-Host": "localhost"})
    brand = await search(client, {"X-Storefront-Host": "demo.localhost:3000"})
    assert direct["currency"] == "USD" and brand["currency"] == "EUR"
    assert len(direct["offers"]) == 6 and direct["providers_failed"] == 0
    o = direct["offers"][0]
    assert set(o["price"]) == {"currency", "fare_amount", "fees_amount", "total_amount", "partner"}  # no cost leak
    assert o["price"]["partner"] is None
    assert Decimal(o["price"]["fees_amount"]) == Decimal("12.00")                        # B2C booking fee
    assert Decimal(o["price"]["total_amount"]) == Decimal(o["price"]["fare_amount"]) + Decimal("12.00")


async def test_anonymous_search_needs_storefront(client):
    body = {"origin": "LHR", "destination": "JFK", "departure_date": DEPART}
    assert (await client.post("/v1/flights/search", json=body)).status_code == 422


async def test_search_validation(client):
    res = await client.post("/v1/flights/search", headers={"X-Storefront-Host": "localhost"},
                            json={"origin": "LHR", "destination": "LHR", "departure_date": DEPART})
    assert res.status_code == 422


# --------------------------------------------------------------- happy path
async def test_book_pay_ticket_and_ledger(client, as_user):
    h = as_user(CUSTOMER)
    booking = await book_and_pay(client, h, return_date=(datetime.now(UTC).date() + timedelta(days=52)).isoformat())
    assert booking["status"] == "ticketed", booking["history"]
    assert [x["to_status"] for x in booking["history"]] == [
        "pending_payment", "payment_authorised", "supplier_booking", "confirmed", "ticketed"]
    assert len(booking["items"]) == 2 and booking["supplier_reference"]
    assert booking["passengers"][0]["ticket_number"].startswith("999")
    assert booking["passengers"][0]["document_number_masked"] == "•••• 4567"
    assert booking["payments"][0]["status"] == "captured"
    assert booking["commercial"] is None, "customers must not see the commercial snapshot"

    rows = await ledger_for(booking["id"])
    total = Decimal(booking["total_amount"])
    assert sum(r.amount for r in rows) == 0
    assert balance(rows, "psp_clearing") == total
    assert balance(rows, "customer_deposits") == 0
    assert -(balance(rows, "supplier_payable") + balance(rows, "markup_revenue")
             + balance(rows, "fee_revenue")) == total

    staff_view = (await client.get(f"/v1/bookings/{booking['id']}", headers=as_user(ADMIN))).json()
    snap = staff_view["commercial"]
    assert Decimal(snap["total_amount"]) == total
    assert Decimal(snap["base_amount"]) + Decimal(snap["markup_amount"]) + Decimal(snap["fees_amount"]) == total

    mine = (await client.get("/v1/bookings", headers=h)).json()
    assert booking["id"] in {b["id"] for b in mine}


async def test_white_label_booking_uses_brand_pricing(client, as_user):
    booking = await book_and_pay(client, as_user(SHOPPER))
    assert booking["status"] == "ticketed" and booking["currency"] == "EUR"
    assert booking["sales_channel"] == "white_label"
    brand_view = (await client.get(f"/v1/bookings/{booking['id']}", headers=as_user(BRAND_ADMIN))).json()
    assert {r["name"] for r in brand_view["commercial"]["applied_rules"]} == {
        "Demo brand markup", "Demo brand per-passenger fee"}
    listed = (await client.get("/v1/admin/bookings", headers=as_user(BRAND_ADMIN))).json()
    assert listed and all(b["sales_channel"] == "white_label" for b in listed)


async def test_create_booking_is_idempotent(client, as_user):
    h = as_user(CUSTOMER)
    offer = pick((await search(client, h))["offers"])
    body = {"offer_id": offer["id"], "expected_total": offer["price"]["total_amount"], "passengers": [ADULT],
            "contact": {"email": "ada@example.com"}}
    k = key()
    first = await client.post("/v1/bookings", json=body, headers={**h, "Idempotency-Key": k})
    again = await client.post("/v1/bookings", json=body, headers={**h, "Idempotency-Key": k})
    assert first.status_code == again.status_code == 201
    assert first.json()["id"] == again.json()["id"]
    assert again.headers["idempotent-replayed"] == "true"


# -------------------------------------------------------------- price & pax checks
async def test_price_change_is_rejected_until_accepted(client, as_user):
    h = as_user(CUSTOMER)
    offer = pick((await search(client, h, origin="DRF"))["offers"])
    res = await create_booking(client, h, offer)
    assert res.status_code == 409 and res.json()["code"] == "price_changed"
    new_total = res.json()["new_total"]
    assert Decimal(new_total) > Decimal(offer["price"]["total_amount"])
    accepted = await create_booking(client, h, offer, expected=new_total)
    assert accepted.status_code == 201
    assert accepted.json()["total_amount"] == new_total


async def test_passengers_must_match_offer(client, as_user):
    h = as_user(CUSTOMER)
    offer = pick((await search(client, h, adults=2))["offers"])
    res = await create_booking(client, h, offer, passengers=[ADULT])
    assert res.status_code == 422


# ------------------------------------------------------------------- failures
async def test_declined_card_then_retry(client, as_user):
    h = as_user(CUSTOMER)
    offer = pick((await search(client, h))["offers"])
    booking_id = (await create_booking(client, h, offer)).json()["id"]
    declined = (await pay(client, h, booking_id, "tok_decline")).json()
    assert declined["status"] == "payment_failed" and declined["can_pay"]
    assert declined["payments"][0]["failure_code"] == "card_declined"
    retried = await pay(client, h, booking_id, "tok_visa")
    assert retried.status_code == 200
    final = (await client.get(f"/v1/bookings/{booking_id}", headers=h)).json()
    assert final["status"] == "ticketed"


async def test_supplier_rejection_voids_payment(client, as_user):
    h = as_user(CUSTOMER)
    booking = await book_and_pay(client, h, passengers=[{**ADULT, "family_name": "Soldout"}])
    assert booking["status"] == "supplier_failed"
    assert booking["payments"][0]["status"] == "voided"
    assert await ledger_for(booking["id"]) == [], "nothing is posted when no money moved"


async def test_transient_supplier_failure_is_resumable(client, as_user):
    h = as_user(CUSTOMER)
    booking = await book_and_pay(client, h, passengers=[{**ADULT, "family_name": "Flaky"}])
    assert booking["status"] == "supplier_booking"      # first attempt failed transiently
    assert await run_job("bookings.fulfil", {"booking_id": booking["id"]}) == "ticketed"
    assert (await client.get(f"/v1/bookings/{booking['id']}", headers=h)).json()["status"] == "ticketed"


# ------------------------------------------------------------------ cancellation
async def test_cancel_saver_refunds_taxes_only(client, as_user):
    h = as_user(CUSTOMER)
    booking = await book_and_pay(client, h, brand="Saver")
    res = await client.post(f"/v1/bookings/{booking['id']}/cancel", json={"reason": "plans changed"},
                            headers={**h, "Idempotency-Key": key()})
    assert res.status_code == 200
    final = (await client.get(f"/v1/bookings/{booking['id']}", headers=h)).json()
    assert final["status"] == "cancelled" and final["customer_refund_status"] == "refunded"
    snap = (await client.get(f"/v1/bookings/{booking['id']}", headers=as_user(ADMIN))).json()["commercial"]
    refund = Decimal(final["customer_refund_amount"])
    assert Decimal(0) < refund < Decimal(snap["base_amount"])        # taxes back, fare kept by supplier
    assert final["payments"][0]["status"] == "partially_refunded"
    rows = await ledger_for(booking["id"])
    assert sum(r.amount for r in rows) == 0
    assert balance(rows, "psp_clearing") == Decimal(final["total_amount"]) - refund


async def test_cancel_flex_refunds_minus_penalty(client, as_user):
    h = as_user(CUSTOMER)
    booking = await book_and_pay(client, h, brand="Flex")
    await client.post(f"/v1/bookings/{booking['id']}/cancel", json={}, headers={**h, "Idempotency-Key": key()})
    final = (await client.get(f"/v1/bookings/{booking['id']}", headers=h)).json()
    snap = (await client.get(f"/v1/bookings/{booking['id']}", headers=as_user(ADMIN))).json()["commercial"]
    assert final["status"] == "cancelled"
    assert Decimal(final["customer_refund_amount"]) == Decimal(snap["base_amount"]) - Decimal("50.00")


async def test_unpaid_booking_cancels_without_supplier(client, as_user):
    h = as_user(CUSTOMER)
    offer = pick((await search(client, h))["offers"])
    booking_id = (await create_booking(client, h, offer)).json()["id"]
    res = await client.post(f"/v1/bookings/{booking_id}/cancel", json={}, headers={**h, "Idempotency-Key": key()})
    assert res.json()["status"] == "cancelled"
    assert (await pay(client, h, booking_id)).status_code == 409


# -------------------------------------------------------------------- isolation
async def test_other_users_cannot_see_or_act_on_a_booking(client, as_user):
    booking = await book_and_pay(client, as_user(CUSTOMER))
    other = as_user(SHOPPER)
    assert (await client.get(f"/v1/bookings/{booking['id']}", headers=other)).status_code == 404
    res = await client.post(f"/v1/bookings/{booking['id']}/cancel", json={},
                            headers={**other, "Idempotency-Key": key()})
    assert res.status_code == 404
    assert (await client.get(f"/v1/bookings/{booking['id']}", headers=as_user(BRAND_ADMIN))).status_code == 404


async def test_offer_cannot_cross_tenants(client, as_user):
    brand_offer = pick((await search(client, as_user(SHOPPER)))["offers"])
    res = await create_booking(client, as_user(CUSTOMER), brand_offer)
    assert res.status_code == 404


async def test_customers_cannot_list_all_bookings(client, as_user):
    assert (await client.get("/v1/admin/bookings", headers=as_user(CUSTOMER))).status_code == 403


# ------------------------------------------------------------- provider routing
async def test_disabling_provider_for_channel_stops_routing(client, as_user):
    admin = as_user(ADMIN)
    url = f"/v1/admin/providers/{MOCK_PROVIDER}/settings"
    off = await client.put(url, json={"scope_type": "channel", "scope_value": "b2c", "is_enabled": False}, headers=admin)
    assert off.status_code == 200
    try:
        res = await search(client, {"X-Storefront-Host": "localhost"})
        assert res["offers"] == [] and res["providers_queried"] == 0
        brand = await search(client, {"X-Storefront-Host": "demo.localhost"})
        assert len(brand["offers"]) == 6, "white-label channel is unaffected"
    finally:
        await client.put(url, json={"scope_type": "channel", "scope_value": "b2c", "is_enabled": True,
                                    "priority": 10}, headers=admin)
    providers = (await client.get("/v1/admin/providers", headers=admin)).json()
    assert providers[0]["calls_24h"] > 0
    logs = (await client.get("/v1/admin/audit-logs", params={"resource_id": MOCK_PROVIDER}, headers=admin)).json()
    assert any(e["action"] == "provider.routing_changed" for e in logs)


async def test_tenant_disable_overrides_channel_enable(client, as_user):
    admin = as_user(ADMIN)
    url = f"/v1/admin/providers/{MOCK_PROVIDER}/settings"
    demo = "00000000-0000-0000-0000-0000000000b1"
    setting = (await client.put(url, json={"scope_type": "tenant", "scope_value": demo, "is_enabled": False},
                                headers=admin)).json()
    try:
        assert (await search(client, {"X-Storefront-Host": "demo.localhost"}))["offers"] == []
    finally:
        sid = next(s["id"] for s in setting["settings"] if s["scope_type"] == "tenant")
        await client.delete(f"{url}/{sid}", headers=admin)


async def test_brand_admin_cannot_manage_providers(client, as_user):
    res = await client.get("/v1/admin/providers", headers=as_user(BRAND_ADMIN))
    assert res.status_code == 403


async def test_circuit_breaker_opens_after_repeated_failures(client):
    redis = runtime().redis
    await redis.delete("cb:mock:open", "cb:mock:failures")
    try:
        for _ in range(5):
            res = await search(client, {"X-Storefront-Host": "localhost"}, destination="ERR")
            assert res["providers_failed"] == 1
        assert await redis.exists("cb:mock:open")
        res = await search(client, {"X-Storefront-Host": "localhost"})
        assert res["providers_failed"] == 1 and res["offers"] == []   # short-circuited, supplier not called
    finally:
        await redis.delete("cb:mock:open", "cb:mock:failures")


# ---------------------------------------------------------- saved travellers
async def test_saved_travellers_on_the_storefront(client, as_user, publishable_key):
    import httpx

    from app.core.config import get_settings

    async with httpx.AsyncClient(timeout=10) as http:
        res = await http.post(f"{get_settings().supabase_url}/auth/v1/signup", headers={"apikey": publishable_key},
                              json={"email": f"saver-{uuid.uuid4().hex[:8]}@example.com", "password": "Password123!"})
        assert res.status_code == 200, res.text
    h = {"Authorization": f"Bearer {res.json()['access_token']}", "X-Storefront-Host": "localhost"}
    assert (await client.get("/v1/me/travellers", headers=h)).json() == []

    # Booking with "save for next time" stores the new passenger once, passport number masked.
    offer = pick((await search(client, h))["offers"])
    res = await client.post("/v1/bookings", headers={**h, "Idempotency-Key": key()}, json={
        "offer_id": offer["id"], "expected_total": offer["price"]["total_amount"], "passengers": [ADULT],
        "contact": {"email": "ada@example.com"}, "save_travellers": True})
    assert res.status_code == 201, res.json()
    [ada] = (await client.get("/v1/me/travellers", headers=h)).json()
    assert (ada["given_name"], ada["document_number_masked"]) == ("Ada", "•••• 4567")

    # Next time the saved traveller is picked by id; the stored passport goes to the airline.
    offer = pick((await search(client, h))["offers"])
    res = await client.post("/v1/bookings", headers={**h, "Idempotency-Key": key()}, json={
        "offer_id": offer["id"], "expected_total": offer["price"]["total_amount"], "save_travellers": True,
        "passengers": [{"traveller_id": ada["id"], "passenger_type": "adult"}], "contact": {"email": "ada@example.com"}})
    assert res.status_code == 201, res.json()
    px = res.json()["passengers"][0]
    assert (px["family_name"], px["document_number_masked"]) == ("Lovelace", "•••• 4567")
    assert len((await client.get("/v1/me/travellers", headers=h)).json()) == 1, "no duplicate on re-use"

    # Add, edit (keeping the passport), remove.
    res = await client.post("/v1/me/travellers", headers=h, json={
        "given_name": "Charles", "family_name": "Babbage", "date_of_birth": "1981-12-26", "document_type": "passport",
        "document_number": "P9876543", "nationality": "GB"})
    assert res.status_code == 201 and len(res.json()) == 2
    charles = next(t for t in res.json() if t["given_name"] == "Charles")
    res = await client.put(f"/v1/me/travellers/{charles['id']}", headers=h, json={
        "title": "mr", "given_name": "Charles", "family_name": "Babbage", "document_type": "passport",
        "date_of_birth": "1981-12-26", "nationality": "GB"})
    assert next(t for t in res.json() if t["id"] == charles["id"])["document_number_masked"] == "•••• 6543"
    assert len((await client.delete(f"/v1/me/travellers/{charles['id']}", headers=h)).json()) == 1

    # Nobody else can use or see them.
    other = {**as_user(CUSTOMER), "X-Storefront-Host": "localhost"}
    assert all(t["id"] != ada["id"] for t in (await client.get("/v1/me/travellers", headers=other)).json())
    assert (await client.delete(f"/v1/me/travellers/{ada['id']}", headers=other)).status_code == 404
    offer = pick((await search(client, other))["offers"])
    res = await client.post("/v1/bookings", headers={**other, "Idempotency-Key": key()}, json={
        "offer_id": offer["id"], "expected_total": offer["price"]["total_amount"],
        "passengers": [{"traveller_id": ada["id"], "passenger_type": "adult"}], "contact": {"email": "x@example.com"}})
    assert res.status_code == 404


# ------------------------------------------------------------ guest checkout
async def test_guest_checkout_and_find_my_booking(client, publishable_key):
    import httpx

    from app.core.config import get_settings

    base = get_settings().supabase_url
    async with httpx.AsyncClient(timeout=10) as http:
        res = await http.post(f"{base}/auth/v1/signup", headers={"apikey": publishable_key}, json={})
        assert res.status_code == 200, res.text  # anonymous sign-in
        guest_token = res.json()["access_token"]
    h = {"Authorization": f"Bearer {guest_token}", "X-Storefront-Host": "localhost"}
    me = (await client.get("/v1/me", headers=h)).json()
    assert me["actor_type"] == "customer" and me["email"] is None

    # A guest books and pays like anyone else, but cannot keep saved travellers.
    email = f"guest-{uuid.uuid4().hex[:8]}@example.com"
    offer = pick((await search(client, h))["offers"])
    res = await client.post("/v1/bookings", headers={**h, "Idempotency-Key": key()}, json={
        "offer_id": offer["id"], "expected_total": offer["price"]["total_amount"], "passengers": [ADULT],
        "contact": {"email": email}, "save_travellers": True})
    assert res.status_code == 201, res.json()
    booking = res.json()
    assert (await pay(client, h, booking["id"])).status_code == 200
    res = await client.get("/v1/me/travellers", headers=h)
    assert res.status_code == 403 and res.json()["code"] == "account_required"

    # Without the session: reference + contact email (any case) on the same storefront, and nothing else.
    async def clear_limit():
        async for k in runtime().redis.scan_iter("ratelimit:booking-find:*"):
            await runtime().redis.delete(k)

    await clear_limit()
    store = {"X-Storefront-Host": "localhost"}
    found = await client.post("/v1/bookings/find", headers=store,
                              json={"reference": booking["reference"].lower(), "email": email.upper()})
    assert found.status_code == 200, found.json()
    assert found.json()["id"] == booking["id"] and found.json()["commercial"] is None
    for wrong in ({"reference": booking["reference"], "email": "someone@example.com"},
                  {"reference": "FZ000000", "email": email}):
        assert (await client.post("/v1/bookings/find", headers=store, json=wrong)).status_code == 404
    brand = {"X-Storefront-Host": "demo.localhost:3000"}
    assert (await client.post("/v1/bookings/find", headers=brand,
                              json={"reference": booking["reference"], "email": email})).status_code == 404
    for _ in range(6):  # 10 lookups per IP per 15 minutes
        await client.post("/v1/bookings/find", headers=store, json={"reference": "FZ000000", "email": email})
    res = await client.post("/v1/bookings/find", headers=store, json={"reference": booking["reference"], "email": email})
    assert res.status_code == 429
    await clear_limit()

    # The guest turns the session into an account: same user, so the booking stays theirs.
    async with httpx.AsyncClient(timeout=10) as http:
        res = await http.put(f"{base}/auth/v1/user", headers={"apikey": publishable_key,
                                                              "Authorization": f"Bearer {guest_token}"},
                             json={"email": email, "password": "Password123!"})
        assert res.status_code == 200, res.text
        res = await http.post(f"{base}/auth/v1/token?grant_type=password", headers={"apikey": publishable_key},
                              json={"email": email, "password": "Password123!"})
        assert res.status_code == 200, res.text
    h = {"Authorization": f"Bearer {res.json()['access_token']}", "X-Storefront-Host": "localhost"}
    assert (await client.get("/v1/me", headers=h)).json()["email"] == email
    assert [b["id"] for b in (await client.get("/v1/bookings", headers=h)).json()] == [booking["id"]]
    assert (await client.get("/v1/me/travellers", headers=h)).status_code == 200

