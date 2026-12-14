"""Agent desk for hotels, cars and cruises: agency staff book for a customer at their website's prices, then the
customer pays by link on the agency's site (cruises: the deposit). Uses the built-in test suppliers."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from tests.integration.test_phase3_agency import key
from tests.integration.test_phase8_white_label import B2B, BRAND_ADMIN, DEMO, SETTINGS, demo_restored  # noqa: F401

pytestmark = pytest.mark.integration
STOREFRONT = {"X-Storefront-Host": "demo.localhost"}
START = (datetime.now(UTC).date() + timedelta(days=50)).isoformat()
END = (datetime.now(UTC).date() + timedelta(days=57)).isoformat()
GUEST = {"passenger_type": "adult", "given_name": "Ada", "family_name": "Lovelace", "date_of_birth": "1985-12-10",
         "gender": "female"}


@pytest.mark.parametrize("product,location", [("hotel", "LON"), ("car", "LHR"), ("cruise", "MIA")])
async def test_desk_books_hotels_cars_and_cruises_paid_by_link(client, as_user, demo_restored, product,  # noqa: F811
                                                                location):
    staff = as_user(BRAND_ADMIN)
    res = await client.put(f"/v1/admin/tenants/{DEMO}/allowed-products", headers=as_user(B2B),
                           json={"allowed_products": ["flights", "hotels", "cars", "cruises"]})
    assert res.status_code == 200, res.json()
    res = await client.put(f"/v1/tenants/{DEMO}/settings", headers=staff,
                           json=SETTINGS | {"products": ["flights", "hotels", "cars", "cruises"]})
    assert res.status_code == 200, res.json()

    email = f"desk-{uuid.uuid4().hex[:8]}@example.com"
    customer = (await client.post(f"/v1/tenants/{DEMO}/desk/customers", headers=staff | {"Idempotency-Key": key()},
                                  json={"full_name": "Ada Lovelace", "email": email})).json()
    body = {"location": location, "start_date": START, "end_date": END, "adults": 1}
    before = (await client.post(f"/v1/products/{product}/search", headers=staff, json=body)).json()["offers"]
    # The agency's own markup for this product (My brand > Markup & fees) is added to desk and website prices. Only
    # one markup rule applies (the lowest priority number), so 20% at priority 1 replaces any default one.
    res = await client.post(f"/v1/tenants/{DEMO}/pricing-rules", headers=staff, json={
        "kind": "markup", "product": product, "name": f"Desk {product} markup", "percent": "20", "priority": 1})
    assert res.status_code == 201, res.json()
    rule = next(r for r in res.json() if r["name"] == f"Desk {product} markup")
    try:
        offers = (await client.post(f"/v1/products/{product}/search", headers=staff, json=body)).json()["offers"]
        same = next(o for o in offers if o["name"] == before[0]["name"] and o["category"] == before[0]["category"])
        assert Decimal(same["price"]["total_amount"]) > Decimal(before[0]["price"]["total_amount"])
        shop = (await client.post(f"/v1/products/{product}/search", headers=STOREFRONT, json=body)).json()["offers"]
        assert offers and offers[0]["price"]["currency"] == "EUR"
        assert offers[0]["price"]["total_amount"] == next(o for o in shop if o["name"] == offers[0]["name"]
                                                           and o["category"] == offers[0]["category"])["price"]["total_amount"]
        offer = offers[0]

        url = f"/v1/tenants/{DEMO}/desk/{product}/bookings"
        res = await client.post(url, headers=staff | {"Idempotency-Key": key()}, json={
            "offer_id": offer["id"], "customer_id": customer["id"], "expected_total": "1.00", "guests": [GUEST]})
        assert res.status_code == 409 and res.json()["code"] == "price_changed"
        res = await client.post(url, headers=staff | {"Idempotency-Key": key()}, json={
            "offer_id": offer["id"], "customer_id": customer["id"], "expected_total": offer["price"]["total_amount"],
            "guests": [GUEST], "save_travellers": True})
        assert res.status_code == 201, res.json()
        booking = res.json()
        assert booking["status"] == "pending_payment" and booking["sales_channel"] == "white_label"
        assert booking["product"] == product and booking["customer_id"] == customer["id"]
        assert booking["contact_email"] == email

        link = (await client.post(f"/v1/tenants/{DEMO}/desk/bookings/{booking['id']}/payment-link", headers=staff,
                                  json={"email": True})).json()
        token = link["url"].rsplit("/pay/", 1)[1]
        res = await client.post(f"/v1/pay/{token}", headers=STOREFRONT, json={"payment_token": "tok_visa"})
        assert res.status_code == 200, res.json()
        paid = (await client.get(f"/v1/bookings/{booking['id']}", headers=staff)).json()
        assert paid["status"] in ("ticketed", "confirmed"), paid["history"]
        # The markup shows as the agency's earning on the booking (My brand > Earnings & payouts).
        st = (await client.get(f"/v1/tenants/{DEMO}/earnings", headers=staff)).json()
        assert any(x["booking_id"] == booking["id"] and x["kind"] == "earning" and Decimal(x["amount"]) > 0
                   for x in st["lines"]), st["lines"][-3:]
    finally:
        res = await client.delete(f"/v1/tenants/{DEMO}/pricing-rules/{rule['id']}", headers=staff)
        assert res.status_code == 200

    # A product the agency no longer sells cannot be searched at the desk either.
    res = await client.put(f"/v1/tenants/{DEMO}/settings", headers=staff, json=SETTINGS)
    assert res.status_code == 200
    res = await client.post(f"/v1/products/{product}/search", headers=staff, json=body)
    assert res.status_code == 403 and res.json()["code"] == "product_disabled"
