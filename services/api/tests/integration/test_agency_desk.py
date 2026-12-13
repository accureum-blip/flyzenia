"""Agent desk for white-label agency staff, payment links and branded documents (docs/AGENCY_CRM.md, part C)."""

import uuid
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from tests.integration.test_phase1_booking import ADULT, SHOPPER, book_and_pay, key, pick, search
from tests.integration.test_phase8_white_label import B2B, BRAND_ADMIN, CUSTOMER, DEMO

pytestmark = pytest.mark.integration
STOREFRONT = {"X-Storefront-Host": "demo.localhost"}


async def desk_booking(client, as_user):
    staff = as_user(BRAND_ADMIN)
    email = f"desk-{uuid.uuid4().hex[:8]}@example.com"
    res = await client.post(f"/v1/tenants/{DEMO}/desk/customers", headers=staff | {"Idempotency-Key": key()},
                            json={"full_name": "Grace Hopper", "email": email, "phone": "+44 20 7946 0001"})
    assert res.status_code == 201, res.json()
    customer = res.json()
    # Staff see their storefront's prices: the same offers and totals a shopper on the agency's site gets.
    offers = (await search(client, staff))["offers"]
    shopper = (await search(client, STOREFRONT))["offers"]
    assert pick(offers)["price"]["total_amount"] == pick(shopper)["price"]["total_amount"]
    assert pick(offers)["price"]["currency"] == "EUR"
    offer = pick(offers)
    res = await client.post(f"/v1/tenants/{DEMO}/desk/bookings", headers=staff | {"Idempotency-Key": key()}, json={
        "offer_id": offer["id"], "customer_id": customer["id"], "expected_total": offer["price"]["total_amount"],
        "passengers": [ADULT], "save_travellers": True})
    assert res.status_code == 201, res.json()
    return customer, res.json()


async def test_agency_staff_book_for_a_customer_who_pays_by_link(client, as_user):
    customer, booking = await desk_booking(client, as_user)
    staff = as_user(BRAND_ADMIN)
    assert booking["status"] == "pending_payment" and booking["sales_channel"] == "white_label"
    assert booking["customer_id"] == customer["id"] and booking["contact_email"] == customer["email"]
    assert booking["booked_by_name"]

    # The customer list and profile, with the saved traveller and the booking.
    found = (await client.get("/v1/admin/customers", headers=staff, params={"q": customer["email"]})).json()
    assert [c["id"] for c in found["items"]] == [customer["id"]]
    profile = (await client.get(f"/v1/admin/customers/{customer['id']}", headers=staff)).json()
    assert [b["id"] for b in profile["bookings"]] == [booking["id"]]
    assert [t["family_name"] for t in profile["travellers"]] == ["Lovelace"]

    # A link to pay on the agency's own site, emailed to the customer.
    url = f"/v1/tenants/{DEMO}/desk/bookings/{booking['id']}/payment-link"
    res = await client.post(url, headers=staff, json={"email": True})
    assert res.status_code == 200, res.json()
    link = res.json()
    assert link["emailed_to"] == customer["email"] and "/pay/" in link["url"]
    assert link["url"].startswith("http://demo.localhost")
    token = link["url"].rsplit("/pay/", 1)[1]
    async with runtime().db.engine.connect() as conn:
        sent = (await conn.execute(text(
            "select payload from public.notifications_outbox where template = 'payment_link' and recipient = :r"),
            {"r": customer["email"]})).scalar_one()
    assert sent["link"] == link["url"] and sent["reference"] == booking["reference"]

    # Opened on the agency's site, without signing in; nowhere else, and not with a changed token.
    page = await client.get(f"/v1/pay/{token}", headers=STOREFRONT)
    assert page.status_code == 200 and page.json()["reference"] == booking["reference"]
    assert page.json()["commercial"] is None
    assert (await client.get(f"/v1/pay/{token}", headers={"X-Storefront-Host": "localhost"})).status_code == 404
    assert (await client.get(f"/v1/pay/{token[:-2]}xx", headers=STOREFRONT)).status_code == 404

    res = await client.post(f"/v1/pay/{token}", headers=STOREFRONT, json={"payment_token": "tok_visa"})
    assert res.status_code == 200, res.json()
    paid = (await client.get(f"/v1/bookings/{booking['id']}", headers=staff)).json()
    assert paid["status"] == "ticketed", paid["history"]
    res = await client.post(f"/v1/pay/{token}", headers=STOREFRONT, json={"payment_token": "tok_visa"})
    assert res.status_code == 409                                   # paid already
    assert (await client.post(url, headers=staff, json={"email": False})).status_code == 409

    # The agency earns its markup and fee on it, as on a storefront sale.
    st = (await client.get(f"/v1/tenants/{DEMO}/earnings", headers=staff)).json()
    assert any(x["booking_id"] == booking["id"] and x["kind"] == "earning" for x in st["lines"])


async def test_branded_itinerary_and_receipt(client, as_user):
    booking = await book_and_pay(client, as_user(SHOPPER))
    for who in (SHOPPER, BRAND_ADMIN):
        for kind in ("itinerary", "receipt"):
            res = await client.get(f"/v1/bookings/{booking['id']}/documents/{kind}", headers=as_user(who))
            assert res.status_code == 200, (who, kind)
            assert res.headers["content-type"] == "application/pdf" and res.content.startswith(b"%PDF")
            assert b"Demo Travel Brand" in res.content and booking["reference"].encode() in res.content
            assert f'{kind}-{booking["reference"]}.pdf' in res.headers["content-disposition"]
    itinerary = (await client.get(f"/v1/bookings/{booking['id']}/documents/itinerary", headers=as_user(SHOPPER)))
    assert booking["passengers"][0]["ticket_number"].encode() in itinerary.content
    receipt = (await client.get(f"/v1/bookings/{booking['id']}/documents/receipt", headers=as_user(SHOPPER)))
    assert f"{D(booking['total_amount']):,.2f} EUR".encode() in receipt.content

    assert (await client.get(f"/v1/bookings/{booking['id']}/documents/itinerary",
                             headers=as_user(CUSTOMER))).status_code == 404
    assert (await client.get(f"/v1/bookings/{booking['id']}/documents/ticket",
                             headers=as_user(SHOPPER))).status_code == 422
    _, unpaid = await desk_booking(client, as_user)
    res = await client.get(f"/v1/bookings/{unpaid['id']}/documents/receipt", headers=as_user(BRAND_ADMIN))
    assert res.status_code == 409 and res.json()["code"] == "not_paid"


async def test_only_the_agencys_own_staff_use_its_desk(client, as_user):
    body = {"full_name": "Nobody Here"}
    for who in (CUSTOMER, SHOPPER, B2B):
        res = await client.post(f"/v1/tenants/{DEMO}/desk/customers", headers=as_user(who) | {"Idempotency-Key": key()},
                                json=body)
        assert res.status_code == 403, who
    res = await client.post(f"/v1/tenants/{DEMO}/desk/bookings/{uuid.uuid4()}/payment-link", headers=as_user(B2B),
                            json={"email": False})
    assert res.status_code == 403
