"""Seat and bag extras end to end, against the mock supplier (which sells both)."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.runtime import runtime
from tests.integration.test_phase1_booking import (
    ADMIN,
    ADULT,
    CUSTOMER,
    SHOPPER,
    balance,
    key,
    ledger_for,
    pay,
    pick,
    search,
)

pytestmark = pytest.mark.integration

RETURN = (datetime.now(UTC).date() + timedelta(days=52)).isoformat()
CHILD = {**ADULT, "passenger_type": "child", "given_name": "Ben", "date_of_birth": "2018-03-01", "gender": "male"}


async def extras_for(client, headers, offer_id):
    res = await client.get(f"/v1/flights/offers/{offer_id}/extras", headers=headers)
    assert res.status_code == 200, res.json()
    return res.json()


def bag(extras, journey=0, passenger_type="adult", number=1):
    return next(s for s in extras["services"] if s["kind"] == "bag" and s["journey_index"] == journey
                and s["passenger_type"] == passenger_type and s["passenger_number"] == number)


def seat(extras, journey=0, passenger_type="adult", number=1, skip=0, priced=None):
    seats = [s for s in extras["services"] if s["kind"] == "seat" and s["journey_index"] == journey
             and s["passenger_type"] == passenger_type and s["passenger_number"] == number
             and (priced is None or (Decimal(s["amount"]) > 0) == priced)]
    return seats[skip]


async def create(client, headers, offer, extras, expected, passengers=None):
    return await client.post("/v1/bookings", headers={**headers, "Idempotency-Key": key()}, json={
        "offer_id": offer["id"], "expected_total": str(expected), "passengers": passengers or [ADULT],
        "contact": {"email": "ada@example.com", "phone": "+44 20 7946 0000"}, "extras": extras})


async def test_extras_listed_with_seat_maps(client, as_user):
    h = as_user(CUSTOMER)
    offer = pick((await search(client, h, return_date=RETURN, children=1))["offers"])
    extras = await extras_for(client, h, offer["id"])
    assert extras["available"] and extras["currency"] == "USD"
    assert {m["journey_index"] for m in extras["seat_maps"]} == {0, 1}
    m = extras["seat_maps"][0]
    assert m["flight"].endswith("LHR-JFK") and m["rows"][0] == ["1A", "1B", "1C", None, "1D", "1E", "1F"]
    b = bag(extras)
    assert b["description"] == "Checked bag up to 23 kg" and b["max_quantity"] == 2 and Decimal(b["amount"]) == 35
    assert bag(extras, passenger_type="child")
    assert "supplier_amount" not in b                                    # supplier cost is not shown
    assert (await extras_for(client, h, offer["id"])) == extras         # served from the cache


async def test_book_with_seat_and_bags_charges_and_ledgers_them(client, as_user):
    h = as_user(CUSTOMER)
    offer = pick((await search(client, h, return_date=RETURN))["offers"])
    extras = await extras_for(client, h, offer["id"])
    b, s = bag(extras), seat(extras, priced=True)
    extras_total = Decimal(b["amount"]) * 2 + Decimal(s["amount"])
    chosen = [{"service_id": b["id"], "quantity": 2}, {"service_id": s["id"]}]
    total = Decimal(offer["price"]["total_amount"]) + extras_total

    stale = await create(client, h, offer, chosen, offer["price"]["total_amount"])
    assert stale.status_code == 409 and stale.json()["code"] == "price_changed"
    assert Decimal(stale.json()["new_total"]) == total

    created = await create(client, h, offer, chosen, total)
    assert created.status_code == 201, created.json()
    booking = created.json()
    assert Decimal(booking["total_amount"]) == total
    assert {(x["kind"], x["quantity"], x["seat"]) for x in booking["extras"]} == {
        ("bag", 2, None), ("seat", 1, s["seat"])}
    assert all(x["passenger_id"] == booking["passengers"][0]["id"] for x in booking["extras"])

    assert (await pay(client, h, booking["id"])).status_code == 200
    booking = (await client.get(f"/v1/bookings/{booking['id']}", headers=h)).json()
    assert booking["status"] == "ticketed", booking["history"]
    assert Decimal(booking["payments"][0]["captured_amount"]) == total

    # The supplier received the extras with the booking.
    raw = await runtime().redis.get(f"mocksup:mock:booking:{booking['reference']}")
    record = json.loads(raw)
    assert {x["id"] for x in record["services"]} == {b["id"], s["id"]}

    rows = await ledger_for(booking["id"])
    assert sum(r.amount for r in rows) == 0 and balance(rows, "psp_clearing") == total
    staff = (await client.get(f"/v1/bookings/{booking['id']}", headers=as_user(ADMIN))).json()["commercial"]
    assert Decimal(staff["extras_amount"]) == extras_total
    assert -balance(rows, "supplier_payable") == Decimal(staff["base_amount"]) + extras_total


async def test_white_label_extras_are_priced_in_brand_currency(client, as_user):
    h = as_user(SHOPPER)
    offer = pick((await search(client, h))["offers"])
    extras = await extras_for(client, h, offer["id"])
    assert extras["currency"] == "EUR"
    b = bag(extras)
    assert Decimal(b["amount"]) != Decimal("35.00")                       # converted from USD
    expected = Decimal(offer["price"]["total_amount"]) + Decimal(b["amount"])
    created = await create(client, h, offer, [{"service_id": b["id"]}], expected)
    assert created.status_code == 201, created.json()
    assert created.json()["extras"][0]["currency"] == "EUR"


async def test_extras_are_validated(client, as_user):
    h = as_user(CUSTOMER)
    offer = pick((await search(client, h, children=1))["offers"])
    total = Decimal(offer["price"]["total_amount"])

    # Chosen without loading the list first: nothing to check them against.
    res = await create(client, h, offer, [{"service_id": "bag-0-adult-1"}], total + 35, [ADULT, CHILD])
    assert res.status_code == 409 and res.json()["code"] == "extras_expired"

    extras = await extras_for(client, h, offer["id"])
    adult_seat = seat(extras, priced=False)
    same_seat = next(s for s in extras["services"] if s["kind"] == "seat" and s["passenger_type"] == "child"
                     and s["seat"] == adult_seat["seat"] and s["journey_index"] == 0)
    res = await create(client, h, offer, [{"service_id": adult_seat["id"]}, {"service_id": same_seat["id"]}],
                       total, [ADULT, CHILD])
    assert res.status_code == 422 and "same seat" in res.json()["detail"]

    two = [{"service_id": adult_seat["id"]}, {"service_id": seat(extras, priced=False, skip=1)["id"]}]
    res = await create(client, h, offer, two, total, [ADULT, CHILD])
    assert res.status_code == 422 and "one seat per passenger" in res.json()["detail"]

    res = await create(client, h, offer, [{"service_id": bag(extras)["id"], "quantity": 3}], total + 105,
                       [ADULT, CHILD])
    assert res.status_code == 422

    res = await create(client, h, offer, [{"service_id": "nope"}], total, [ADULT, CHILD])
    assert res.status_code == 422

    free = seat(extras, passenger_type="child", priced=False, skip=1)
    ok = await create(client, h, offer, [{"service_id": adult_seat["id"]}, {"service_id": free["id"]}], total,
                      [ADULT, CHILD])
    assert ok.status_code == 201, ok.json()
    child_id = ok.json()["passengers"][1]["id"]
    assert {x["passenger_id"] for x in ok.json()["extras"]} == {ok.json()["passengers"][0]["id"], child_id}
