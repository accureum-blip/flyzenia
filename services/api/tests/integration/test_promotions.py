"""Promo codes and offers on the platform's own website (docs/AGENCY_CRM.md, "Promotions"): managed by platform
staff in the console, applied at checkout, recorded on the booking and in the ledger; never for agents, agency
websites or API clients."""

import secrets
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from tests.integration.test_phase1_booking import (
    ADMIN,
    ADULT,
    BRAND_ADMIN,
    CUSTOMER,
    balance,
    key,
    ledger_for,
    pay,
    pick,
    search,
)
from tests.integration.test_phase3_agency import SKY_AGENT, SKY_OWNER
from tests.integration.test_products import CONTACT, GUEST, GUEST2

pytestmark = pytest.mark.integration
PLATFORM_SITE = {"X-Storefront-Host": "localhost"}
AGENCY_SITE = {"X-Storefront-Host": "demo.localhost"}
# Trips on dates no other test uses, so automatic offers made here touch nothing else.
FAR = datetime.now(UTC).date() + timedelta(days=300 + secrets.randbelow(40))


def code(prefix: str = "T") -> str:
    return f"{prefix}{secrets.token_hex(4).upper()}"


async def create(client, h, **body):
    base = {"name": "Test offer", "kind": "percent", "value": "10", "travel_from": FAR.isoformat(),
            "travel_to": FAR.isoformat()}
    res = await client.post("/v1/admin/promotions", headers=h, json=base | body)
    assert res.status_code == 201, res.json()
    return res.json()


async def quote(client, h, offer_id, product="flight", promo=None):
    return await client.post("/v1/promotions/quote", headers=h,
                             json={"offer_id": offer_id, "product": product, "code": promo})


async def book_flight(client, h, offer, expected, promo=None):
    return await client.post("/v1/bookings", headers=h | {"Idempotency-Key": key()}, json={
        "offer_id": offer["id"], "expected_total": str(expected), "passengers": [ADULT], "promo_code": promo,
        "contact": {"email": "ada@example.com", "phone": "+44 20 7946 0000"}})


async def end(client, h, promotion):
    """Remove what the test made (there is no delete in the API: promotions are paused or ended)."""
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("delete from public.promotion_redemptions where promotion_id = :p"),
                           {"p": promotion["id"]})
        await conn.execute(text("delete from public.promotions where id = :p"), {"p": promotion["id"]})


async def test_promo_code_on_a_flight(client, as_user):
    staff, h = as_user(ADMIN), as_user(CUSTOMER)
    promo = await create(client, staff, code=code().lower(), name="Ten off", kind="percent", value="10",
                         max_discount="25", currency="USD", products=["flight"])
    try:
        assert promo["code"] == promo["code"].upper() and promo["state"] == "live" and promo["uses"] == 0
        offer = pick((await search(client, h, departure_date=FAR.isoformat()))["offers"])
        total = D(offer["price"]["total_amount"])
        q = (await quote(client, h, offer["id"], promo=promo["code"])).json()
        expected_discount = min((total * D("0.10")).quantize(D("0.01")), D(25))
        assert q["applied"] and not q["automatic"] and D(q["discount_amount"]) == expected_discount, q
        assert D(q["total_after"]) == total - expected_discount

        unknown = await quote(client, h, offer["id"], promo="NOPE-NOPE")
        assert unknown.status_code == 422 and unknown.json()["code"] == "promo_not_found"
        # The price without the discount is not what the customer agreed to.
        stale = await book_flight(client, h, offer, total, promo["code"])
        assert stale.status_code == 409 and D(stale.json()["new_total"]) == total - expected_discount

        res = await book_flight(client, h, offer, total - expected_discount, promo["code"])
        assert res.status_code == 201, res.json()
        b = res.json()
        assert D(b["total_amount"]) == total - expected_discount
        assert b["promotion"] == promo["code"] and D(b["promo_discount_amount"]) == expected_discount

        # Once per customer.
        again = pick((await search(client, h, departure_date=FAR.isoformat()))["offers"])
        used = await quote(client, h, again["id"], promo=promo["code"])
        assert used.status_code == 422 and used.json()["code"] == "promo_already_used"

        assert (await pay(client, h, b["id"])).status_code == 200
        b = (await client.get(f"/v1/bookings/{b['id']}", headers=h)).json()
        assert b["status"] == "ticketed", b["history"]
        rows = await ledger_for(b["id"])
        assert sum(r.amount for r in rows) == 0
        assert balance(rows, "promotion_discounts") == expected_discount
        assert balance(rows, "psp_clearing") == total - expected_discount
        receipt = await client.get(f"/v1/bookings/{b['id']}/documents/receipt", headers=h)
        assert receipt.status_code == 200 and receipt.headers["content-type"] == "application/pdf"

        listed = next(p for p in (await client.get("/v1/admin/promotions", headers=staff)).json()
                      if p["id"] == promo["id"])
        assert listed["uses"] == 1 and D(listed["discount_given"]["USD"]) == expected_discount
        used_by = (await client.get(f"/v1/admin/promotions/{promo['id']}/redemptions", headers=staff)).json()
        assert [r["reference"] for r in used_by] == [b["reference"]]
    finally:
        await end(client, staff, promo)


async def test_automatic_offer_and_agents_get_nothing(client, as_user):
    staff, h = as_user(ADMIN), as_user(CUSTOMER)
    offer_promo = await create(client, staff, name="Winter sale", kind="fixed", value="15", currency="USD",
                               featured=True)
    coded = await create(client, staff, code=code("A"), name="Agents never", kind="percent", value="50")
    try:
        offer = pick((await search(client, h, departure_date=FAR.isoformat()))["offers"])
        total = D(offer["price"]["total_amount"])
        q = (await quote(client, h, offer["id"])).json()
        assert q["applied"] and q["automatic"] and q["name"] == "Winter sale" and D(q["discount_amount"]) == 15
        # A code replaces the automatic offer (no stacking).
        q2 = (await quote(client, h, offer["id"], promo=coded["code"])).json()
        assert q2["code"] == coded["code"] and D(q2["discount_amount"]) == (total / 2).quantize(D("0.01"), ROUND_HALF_UP)
        # The automatic offer applies at booking without a code.
        res = await book_flight(client, h, offer, total - 15)
        assert res.status_code == 201, res.json()
        assert res.json()["promotion"] == "Winter sale"

        # The website shows featured offers; agency websites get none.
        shown = (await client.get("/v1/promotions/offers", headers=PLATFORM_SITE)).json()
        assert any(o["name"] == "Winter sale" for o in shown)
        assert (await client.get("/v1/promotions/offers", headers=AGENCY_SITE)).json() == []

        # A white-label agency's website: no offer, and codes are refused.
        shop = pick((await search(client, AGENCY_SITE, departure_date=FAR.isoformat()))["offers"])
        assert not (await quote(client, AGENCY_SITE, shop["id"])).json()["applied"]
        refused = await quote(client, AGENCY_SITE, shop["id"], promo=coded["code"])
        assert refused.status_code == 422 and refused.json()["code"] == "promo_not_eligible"

        # Agents on the agent desk: nothing either.
        agent = as_user(SKY_AGENT)
        desk = (await search(client, agent, departure_date=FAR.isoformat()))["offers"][0]
        assert not (await quote(client, agent, desk["id"])).json()["applied"]
        refused = await quote(client, agent, desk["id"], promo=coded["code"])
        assert refused.status_code == 422 and refused.json()["code"] == "promo_not_eligible"

        # Paused: gone.
        await client.patch(f"/v1/admin/promotions/{offer_promo['id']}", headers=staff, json={"status": "paused"})
        offer = pick((await search(client, h, departure_date=FAR.isoformat()))["offers"])
        assert not (await quote(client, h, offer["id"])).json()["applied"]
    finally:
        await end(client, staff, offer_promo)
        await end(client, staff, coded)


async def test_hotel_promo_and_rules(client, as_user):
    staff, h = as_user(ADMIN), as_user(CUSTOMER)
    promo = await create(client, staff, code=code("H"), name="Hotels 20", kind="percent", value="20",
                         products=["hotel"], min_spend="1", currency="USD", per_customer_limit=None)
    try:
        flight = pick((await search(client, h, departure_date=FAR.isoformat()))["offers"])
        wrong = await quote(client, h, flight["id"], promo=promo["code"])
        assert wrong.status_code == 422 and wrong.json()["code"] == "promo_not_applicable"

        res = await client.post("/v1/products/hotel/search", headers=h, json={
            "location": "LIS", "start_date": FAR.isoformat(), "end_date": (FAR + timedelta(days=3)).isoformat(),
            "adults": 2})
        hotel = res.json()["offers"][0]
        total = D(hotel["price"]["total_amount"])
        q = (await quote(client, h, hotel["id"], product="hotel", promo=promo["code"])).json()
        discount = D(q["discount_amount"])
        assert q["applied"] and discount > 0 and D(q["total_after"]) == total - discount
        res = await client.post("/v1/products/hotel/bookings", headers=h | {"Idempotency-Key": key()}, json={
            "offer_id": hotel["id"], "expected_total": str(total - discount), "guests": [GUEST, GUEST2],
            "contact": CONTACT, "promo_code": promo["code"]})
        assert res.status_code == 201, res.json()
        assert D(res.json()["total_amount"]) == total - discount and res.json()["promotion"] == promo["code"]
    finally:
        await end(client, staff, promo)


async def test_only_platform_staff_manage_promotions(client, as_user):
    body = {"name": "Nope", "kind": "percent", "value": "5"}
    for who in (CUSTOMER, BRAND_ADMIN, SKY_OWNER):  # partner owners and brand admins hold pricing.* too
        res = await client.post("/v1/admin/promotions", headers=as_user(who), json=body)
        assert res.status_code == 403, (who, res.json())
    assert (await client.get("/v1/admin/promotions", headers=as_user(SKY_OWNER))).status_code == 403
    staff = as_user(ADMIN)
    bad = await client.post("/v1/admin/promotions", headers=staff, json=body | {"kind": "fixed"})
    assert bad.status_code == 422   # fixed amounts need a currency
    dup = code("D")
    first = await create(client, staff, code=dup)
    try:
        again = await client.post("/v1/admin/promotions", headers=staff, json=body | {"code": dup})
        assert again.status_code == 409
    finally:
        await end(client, staff, first)
