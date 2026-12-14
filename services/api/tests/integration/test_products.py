"""Hotels, cars and cruises through the test suppliers (docs/AGENCY_CRM.md, part D): search, price with the
product's own rules, book, pay, vouchers, documents, cancellation and agency earnings."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from tests.integration.test_phase1_booking import SHOPPER, key, pay
from tests.integration.test_phase8_white_label import B2B, BRAND_ADMIN, CUSTOMER, DEMO, SETTINGS, STOREFRONT

pytestmark = pytest.mark.integration
START = datetime.now(UTC).date() + timedelta(days=40)
GUEST = {"passenger_type": "adult", "given_name": "Grace", "family_name": "Hopper"}
GUEST2 = {"passenger_type": "adult", "given_name": "Alan", "family_name": "Turing"}
CONTACT = {"email": "grace@example.com", "phone": "+44 20 7946 0000"}


async def product_search(client, headers, product="hotel", location="LIS", nights=3, **extra):
    body = {"location": location, "start_date": START.isoformat(),
            "end_date": (START + timedelta(days=nights)).isoformat(), "adults": 2, **extra}
    res = await client.post(f"/v1/products/{product}/search", json=body, headers=headers)
    assert res.status_code == 200, res.json()
    return res.json()


async def book(client, headers, offer, guests=None, expected=None, product="hotel"):
    return await client.post(f"/v1/products/{product}/bookings", headers=headers | {"Idempotency-Key": key()}, json={
        "offer_id": offer["id"], "expected_total": expected or offer["price"]["total_amount"],
        "guests": guests or [GUEST, GUEST2], "contact": CONTACT})


async def snapshot(booking_id):
    async with runtime().db.engine.connect() as conn:
        return (await conn.execute(text(
            "select supplier_amount, markup_amount, fees_amount, applied_rules from "
            "public.booking_commercial_snapshots where booking_id = :b"), {"b": booking_id})).one()


async def test_customer_books_pays_and_cancels_a_hotel(client, as_user):
    h = as_user(CUSTOMER)
    found = await product_search(client, h)
    assert found["product"] == "hotel" and found["providers_failed"] == 0 and len(found["offers"]) == 8
    totals = [D(o["price"]["total_amount"]) for o in found["offers"]]
    assert totals == sorted(totals)
    offer = next(o for o in found["offers"] if o["refundable"])
    assert offer["guests"] == {"adult": 2} and offer["facts"]["nights"] == 3 and offer["source"] is None

    # Re-validation keeps the price; booking needs the guests the offer was searched for.
    fresh = (await client.get(f"/v1/products/hotel/offers/{offer['id']}", headers=h)).json()
    assert fresh["price_changed"] is False and fresh["price"] == offer["price"]
    assert (await book(client, h, offer, guests=[GUEST])).status_code == 422
    assert (await book(client, h, offer, product="car")).status_code == 404

    res = await book(client, h, offer)
    assert res.status_code == 201, res.json()
    booking = res.json()
    assert booking["product"] == "hotel" and booking["status"] == "pending_payment"
    item = booking["items"][0]
    assert item["product_type"] == "hotel" and item["stay"]["name"] == offer["name"] and item["segments"] == []
    assert item["origin"] == item["destination"] == "LIS"
    assert "hotel_id" in offer["facts"] and "hotel_id" not in item["stay"]["facts"]   # grouping only

    # Priced with the platform's hotel markup (10%), not the flight rules (5% markup, B2C booking fee).
    snap = await snapshot(booking["id"])
    assert [r["name"] for r in snap.applied_rules] == ["Platform hotel markup"]
    assert snap.fees_amount == 0 and snap.markup_amount == (snap.supplier_amount * D("0.10")).quantize(D("0.01"))

    paid = await pay(client, h, booking["id"])
    assert paid.status_code == 200, paid.json()
    booking = (await client.get(f"/v1/bookings/{booking['id']}", headers=h)).json()
    assert booking["status"] == "ticketed", booking["history"]
    vouchers = [p["ticket_number"] for p in booking["passengers"]]
    assert all(v and v.startswith(booking["supplier_reference"]) for v in vouchers) and len(set(vouchers)) == 2
    async with runtime().db.engine.connect() as conn:
        sent = (await conn.execute(text(
            "select template, payload from public.notifications_outbox where dedupe_key like :k order by created_at"),
            {"k": f"%:{booking['id']}"})).all()
    assert [s.template for s in sent] == ["stay_confirmed", "stay_vouchers"]
    assert offer["name"] in sent[0].payload["route"]

    voucher = await client.get(f"/v1/bookings/{booking['id']}/documents/itinerary", headers=h)
    assert voucher.status_code == 200 and voucher.content.startswith(b"%PDF")
    assert f"voucher-{booking['reference']}.pdf" in voucher.headers["content-disposition"]
    receipt = await client.get(f"/v1/bookings/{booking['id']}/documents/receipt", headers=h)
    assert receipt.status_code == 200 and receipt.content.startswith(b"%PDF")

    listed = (await client.get("/v1/bookings", headers=h)).json()
    mine = next(b for b in listed if b["id"] == booking["id"])
    assert mine["product"] == "hotel" and mine["title"] == offer["name"]

    # Refundable: the supplier returns everything; as for flights, the customer gets that back.
    res = await client.post(f"/v1/bookings/{booking['id']}/cancel", json={"reason": "plans changed"},
                            headers=h | {"Idempotency-Key": key()})
    assert res.status_code == 200, res.json()
    done = (await client.get(f"/v1/bookings/{booking['id']}", headers=h)).json()
    assert done["status"] == "cancelled" and D(done["customer_refund_amount"]) == snap.supplier_amount


async def test_cars_and_cruises_and_supplier_problems(client, as_user):
    h = as_user(CUSTOMER)
    cars = await product_search(client, h, "car", "FAO", nights=5)
    assert len(cars["offers"]) == 8 and all(o["product"] == "car" for o in cars["offers"])
    cruises = await product_search(client, h, "cruise", "BCN", nights=7, children=1)
    assert len(cruises["offers"]) == 6 and cruises["offers"][0]["guests"] == {"adult": 2, "child": 1}

    # A failing supplier is reported, not raised.
    failed = await product_search(client, h, "hotel", "ERR")
    assert failed["offers"] == [] and failed["providers_failed"] == 1

    # The price rises before booking: the old total is refused with the new one.
    offer = (await product_search(client, h, "car", "DRF"))["offers"][0]
    res = await book(client, h, offer, product="car")
    assert res.status_code == 409 and res.json()["code"] == "price_changed"
    res = await book(client, h, offer, expected=res.json()["new_total"], product="car")
    assert res.status_code == 201, res.json()

    # The supplier refuses at booking time: the customer is not charged.
    offer = next(o for o in (await product_search(client, h, "cruise", "PMI"))["offers"])
    res = await book(client, h, offer, product="cruise",
                     guests=[GUEST, GUEST2 | {"family_name": "Soldout"}])
    assert res.status_code == 201
    await pay(client, h, res.json()["id"])
    failed_booking = (await client.get(f"/v1/bookings/{res.json()['id']}", headers=h)).json()
    assert failed_booking["status"] == "supplier_failed", failed_booking["history"]


@pytest.fixture
async def demo_hotels(client, as_user):
    res = await client.put(f"/v1/admin/tenants/{DEMO}/allowed-products", headers=as_user(B2B),
                           json={"allowed_products": ["flights", "hotels"]})
    assert res.status_code == 200
    res = await client.put(f"/v1/tenants/{DEMO}/settings", headers=as_user(BRAND_ADMIN),
                           json=SETTINGS | {"products": ["flights", "hotels"]})
    assert res.status_code == 200, res.json()
    yield
    await client.put(f"/v1/tenants/{DEMO}/settings", headers=as_user(BRAND_ADMIN), json=SETTINGS)
    await client.put(f"/v1/admin/tenants/{DEMO}/allowed-products", headers=as_user(B2B),
                     json={"allowed_products": ["flights"]})


async def test_agency_sells_only_enabled_products_with_its_own_markup(client, as_user):
    res = await client.post("/v1/products/hotel/search", headers=STOREFRONT, json={
        "location": "LIS", "start_date": START.isoformat(), "end_date": (START + timedelta(days=2)).isoformat()})
    assert res.status_code == 403 and res.json()["code"] == "product_disabled"


async def test_agency_hotel_sale_earns_its_markup(client, as_user, demo_hotels):
    assert (await client.post("/v1/products/car/search", headers=STOREFRONT, json={
        "location": "LIS", "start_date": START.isoformat(),
        "end_date": (START + timedelta(days=2)).isoformat()})).status_code == 403

    shopper = as_user(SHOPPER)
    offers = (await product_search(client, STOREFRONT))["offers"]
    assert offers and offers[0]["price"]["currency"] == "EUR"
    offer = (await product_search(client, shopper))["offers"][0]
    res = await book(client, shopper, offer)
    assert res.status_code == 201, res.json()
    booking = res.json()
    assert booking["sales_channel"] == "white_label" and booking["product"] == "hotel"
    snap = await snapshot(booking["id"])
    assert [r["name"] for r in snap.applied_rules] == ["Demo brand hotel markup"]

    assert (await pay(client, shopper, booking["id"])).status_code == 200
    async with runtime().db.engine.connect() as conn:
        earning = (await conn.execute(text(
            "select kind, markup_amount, amount from public.tenant_earnings where booking_id = :b"),
            {"b": booking["id"]})).one()
    assert earning.kind == "earning" and earning.amount == earning.markup_amount > 0

    # The brand's sales report splits sales by product.
    rows = (await client.get(f"/v1/tenants/{DEMO}/reports/sales", headers=as_user(BRAND_ADMIN),
                             params={"group_by": "product"})).json()
    assert "hotel" in {r["key"] for r in rows}


async def test_one_way_car_with_young_driver(client, as_user):
    h = as_user(CUSTOMER)
    same = (await product_search(client, h, "car", "FAO", nights=5))["offers"]
    one_way = (await product_search(client, h, "car", "FAO", nights=5, end_location="lis", start_time="09:30",
                                    driver_age=22))["offers"]
    pick = next(o for o in one_way if o["refundable"])
    base = next(o for o in same if o["name"] == pick["name"] and o["refundable"])
    assert pick["end_location"] == "LIS" and base["end_location"] is None
    assert D(pick["price"]["total_amount"]) > D(base["price"]["total_amount"])
    assert "One-way fee" in pick["facts"]["fees"] and "Young driver" in pick["facts"]["fees"]
    assert pick["start_at"].startswith(f"{START.isoformat()}T09:30")

    res = await book(client, h, pick, product="car")
    assert res.status_code == 201, res.json()
    item = res.json()["items"][0]
    assert (item["origin"], item["destination"]) == ("FAO", "LIS") and item["stay"]["end_location"] == "LIS"

    # Hotels ignore a drop-off place; bad ages are refused.
    hotel = (await product_search(client, h, "hotel", "LIS", end_location="OPO"))["offers"][0]
    assert hotel["end_location"] is None
    bad = await client.post("/v1/products/hotel/search", headers=h, json={
        "location": "LIS", "start_date": START.isoformat(), "end_date": (START + timedelta(days=2)).isoformat(),
        "children": 1, "child_ages": [4, 6]})
    assert bad.status_code == 422
