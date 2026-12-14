"""Agency polish (docs/AGENCY_CRM.md, part H): the agency's logo on its PDFs, markup by airline and cabin,
sales by product, and CSV exports of payouts and desk bookings."""

import csv
import io
from decimal import Decimal as D

import PIL.Image
import pytest

from tests.integration.test_phase1_booking import SHOPPER, book_and_pay
from tests.integration.test_phase3_agency import SKY_AGENT
from tests.integration.test_phase8_white_label import BRAND_ADMIN, DEMO, STOREFRONT, search

pytestmark = pytest.mark.integration


def png() -> bytes:
    buf = io.BytesIO()
    img = PIL.Image.new("RGBA", (240, 80), (0, 0, 0, 0))
    img.paste((15, 118, 110, 255), (10, 10, 230, 70))
    img.save(buf, "PNG")
    return buf.getvalue()


def rows(res) -> list[dict[str, str]]:
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/csv"), res.text[:200]
    return list(csv.DictReader(io.StringIO(res.text)))


async def test_agency_logo_on_its_documents(client, as_user):
    admin = as_user(BRAND_ADMIN)
    booking = await book_and_pay(client, as_user(SHOPPER))
    plain = await client.get(f"/v1/bookings/{booking['id']}/documents/itinerary", headers=admin)
    assert plain.status_code == 200 and b"/Subtype /Image" not in plain.content
    res = await client.post(f"/v1/tenants/{DEMO}/branding/logo", headers=admin,
                            files={"file": ("logo.png", png(), "image/png")})
    assert res.status_code == 200, res.json()
    try:
        for kind in ("itinerary", "receipt"):
            doc = await client.get(f"/v1/bookings/{booking['id']}/documents/{kind}", headers=admin)
            assert doc.status_code == 200 and doc.content.count(b"/Subtype /Image") == 1, kind
            assert b"/Im0 Do" in doc.content and b"Demo Travel Brand" in doc.content
    finally:
        assert (await client.delete(f"/v1/tenants/{DEMO}/branding/logo", headers=admin)).status_code == 200
    again = await client.get(f"/v1/bookings/{booking['id']}/documents/itinerary", headers=admin)
    assert b"/Subtype /Image" not in again.content


def totals_by_carrier(result: dict) -> dict[str, D]:
    out: dict[str, D] = {}
    for o in result["offers"]:
        out.setdefault(f"{o['validating_carrier']}:{o['fare']['brand']}", D(o["price"]["total_amount"]))
    return out


async def test_markup_by_airline_and_cabin(client, as_user):
    admin = as_user(BRAND_ADMIN)
    before = totals_by_carrier((await search(client, STOREFRONT)).json())
    carriers = {k.split(":")[0] for k in before}
    carrier = sorted(carriers)[0]
    business_before = totals_by_carrier((await search(client, STOREFRONT, cabin="business")).json())
    res = await client.post(f"/v1/tenants/{DEMO}/pricing-rules", headers=admin, json={
        "kind": "markup", "name": f"{carrier} economy", "percent": "15", "priority": 1,
        "conditions": {"carrier": carrier, "cabin": "economy"}})
    assert res.status_code == 201, res.json()
    rule = next(r for r in res.json() if r["name"] == f"{carrier} economy")
    assert rule["conditions"] == {"carrier": carrier, "cabin": "economy"}
    try:
        after = totals_by_carrier((await search(client, STOREFRONT)).json())
        for k, total in after.items():
            if k.startswith(f"{carrier}:"):
                assert total > before[k], k
            else:
                assert total == before[k], k
        assert totals_by_carrier((await search(client, STOREFRONT, cabin="business")).json()) == business_before
    finally:
        assert (await client.delete(f"/v1/tenants/{DEMO}/pricing-rules/{rule['id']}", headers=admin)).status_code == 200

    # Airline and cabin only make sense for flights.
    res = await client.post(f"/v1/tenants/{DEMO}/pricing-rules", headers=admin, json={
        "kind": "markup", "product": "hotel", "name": "Hotels on BA", "percent": "5",
        "conditions": {"carrier": "BA"}})
    assert res.status_code == 422


async def test_sales_by_product_and_csv_exports(client, as_user):
    admin = as_user(BRAND_ADMIN)
    await book_and_pay(client, as_user(SHOPPER))
    flights = (await client.get(f"/v1/tenants/{DEMO}/reports/sales", headers=admin,
                                params={"group_by": "product", "product": "flight"})).json()
    assert flights and {r["key"] for r in flights} == {"flight"}
    none = (await client.get(f"/v1/tenants/{DEMO}/reports/sales", headers=admin,
                             params={"group_by": "day", "product": "cruise"}))
    assert none.status_code == 200 and all(r["bookings"] >= 0 for r in none.json())
    sheet = rows(await client.get(f"/v1/tenants/{DEMO}/reports/sales", headers=admin,
                                  params={"group_by": "day", "product": "flight", "format": "csv"}))
    assert sheet and "sales" in sheet[0]
    assert "brand-sales-flight-by-day.csv" in (await client.get(
        f"/v1/tenants/{DEMO}/reports/sales", headers=admin,
        params={"group_by": "day", "product": "flight", "format": "csv"})).headers["content-disposition"]

    # Saved reports keep the product.
    res = await client.post("/v1/reports/saved", headers=admin, json={
        "name": "Flights by month", "report": "brand_sales", "group_by": "month", "tenant_id": DEMO,
        "product": "flight"})
    assert res.status_code == 201, res.json()
    assert res.json()["params"]["product"] == "flight"
    assert (await client.delete(f"/v1/reports/saved/{res.json()['id']}", headers=admin)).status_code in (200, 204)

    payouts = await client.get(f"/v1/tenants/{DEMO}/payouts", headers=admin, params={"format": "csv"})
    assert payouts.status_code == 200 and payouts.text.splitlines()[0].startswith("id,payout_number")

    agent = as_user(SKY_AGENT)
    listed = (await client.get("/v1/partner/bookings", headers=agent)).json()
    sheet = rows(await client.get("/v1/partner/bookings", headers=agent, params={"format": "csv", "limit": 1000}))
    assert {r["reference"] for r in sheet} >= {b["reference"] for b in listed}
