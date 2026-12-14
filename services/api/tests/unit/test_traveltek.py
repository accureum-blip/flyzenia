"""Traveltek adapter against Fusion-shaped JSON answers (token, cruiseresults, cruisecabingrades, basketadd, book,
cancelbooking)."""

import json
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.suppliers.base import BookingPassenger, OfferNotFound, SupplierRejected, SupplierUnavailable
from app.suppliers.products import ProductSearchCriteria
from app.suppliers.registry import ADAPTERS, PRODUCT_ADAPTERS, build_product_provider
from app.suppliers.traveltek import TraveltekProvider, _decode, _encode

URL = "https://fusion.test.example/0.9"
SETTINGS = {"base_url": URL, "sid": "52000", "currency": "GBP"}
SECRETS = {"username": "agency", "password": "pw"}
SAIL = date.today() + timedelta(days=150)
DUE = SAIL - timedelta(days=90)


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.data.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.data[key] = value

    async def delete(self, key: str) -> None:
        self.data.pop(key, None)


def sailing(cid: str, port: dict[str, str], nights: int = 7, start: date = SAIL) -> dict[str, Any]:
    return {"codetocruiseid": cid, "resultno": "1_" + cid, "name": "Western Mediterranean", "nights": nights,
            "startdate": start.isoformat(), "embarkport": port, "ship": {"name": "Aurora Star"},
            "line": {"name": "Sunline Cruises"}, "ports": [{"name": "Marseille"}, {"name": "Rome"}],
            "cheapestinside": "899.00", "cheapestoceanview": "1099.00", "cheapestbalcony": "1499.00",
            "cheapestsuite": None, "currency": "GBP"}


RESULTS = {"sessionkey": "sk-1", "results": [
    sailing("c1", {"code": "BCN", "name": "Barcelona"}),
    sailing("c2", {"code": "PMI", "name": "Palma"}),               # other port
    sailing("c3", {"code": "BCN", "name": "Barcelona"}, nights=10),   # other length
]}
GRADES = {"grades": [
    {"gradeno": "IA", "name": "Inside A", "cabintype": "inside", "price": "949.00", "deposit": "200.00",
     "balancedue": DUE.isoformat(), "ratecode": "BEST"},
    {"gradeno": "IB", "name": "Inside B", "cabintype": "inside", "price": "919.00", "deposit": "200.00",
     "balancedue": DUE.isoformat(), "ratecode": "BEST"},
    {"gradeno": "BA", "name": "Balcony A", "cabintype": "balcony", "price": "1549.00", "deposit": "300.00",
     "balancedue": DUE.isoformat()},
    {"gradeno": "IC", "name": "Inside C", "cabintype": "inside", "price": "800.00", "available": "N"},
]}


def provider(handler: Callable[[httpx.Request], httpx.Response], redis: FakeRedis | None = None,
             secrets: dict[str, str] | None = None) -> TraveltekProvider:
    return TraveltekProvider("tt", SETTINGS, SECRETS if secrets is None else secrets, redis or FakeRedis(),
                             transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def router(seen: list[httpx.Request], answers: dict[str, Any]) -> Callable[[httpx.Request], httpx.Response]:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        name = request.url.path.rsplit("/", 1)[-1]
        if name == "token.pl":
            return httpx.Response(200, json={"access_token": "tok-1", "expires_in": 3600})
        answer = answers[name]
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)
    return handle


def criteria(port: str = "BCN") -> ProductSearchCriteria:
    return ProductSearchCriteria(product="cruise", location=port, start_date=SAIL, end_date=SAIL + timedelta(days=7),
                                 adults=2)


async def test_search_keeps_the_port_and_length_and_offers_each_cabin_type():
    seen: list[httpx.Request] = []
    redis = FakeRedis()
    p = provider(router(seen, {"cruiseresults.pl": RESULTS}), redis)
    offers = await p.search(criteria())
    assert [o.category.split(" · ")[0] for o in offers] == ["Inside", "Ocean view", "Balcony"]
    assert [o.total_amount for o in offers] == [Decimal("899.00"), Decimal("1099.00"), Decimal("1499.00")]
    first = offers[0]
    assert first.name == "Aurora Star: Western Mediterranean" and first.location_name == "Barcelona"
    assert first.details["itinerary"] == "Marseille, Rome" and first.details["line"] == "Sunline Cruises"
    assert first.details["cabin_number"] == "Assigned by the cruise line"
    assert first.end_at.date() == SAIL + timedelta(days=7) and first.deposit_amount is None   # priced later

    token, search = seen
    assert token.headers["authorization"].startswith("Basic ")
    assert search.headers["authorization"] == "Bearer tok-1"
    q = search.url.params
    assert q["sid"] == "52000" and q["startdate"] == SAIL.isoformat() and q["minnights"] == q["maxnights"] == "7"
    assert "children" not in q
    # The token is reused (and shared through Redis) until it expires.
    await provider(router(seen, {"cruiseresults.pl": RESULTS}), redis).search(criteria())
    assert [r.url.path.rsplit("/", 1)[-1] for r in seen[2:]] == ["cruiseresults.pl"]


async def test_price_picks_the_cheapest_available_grade_with_deposit():
    seen: list[httpx.Request] = []
    p = provider(router(seen, {"cruiseresults.pl": RESULTS, "cruisecabingrades.pl": GRADES}))
    inside = (await p.search(criteria()))[0]
    priced = await p.price(inside.offer_ref)
    assert priced.total_amount == Decimal("919.00") and priced.details["grade"] == "Inside B"
    assert priced.deposit_amount == Decimal("200.00") and priced.balance_due == DUE
    assert "non-refundable" in priced.cancellation_policy and not priced.refundable
    q = seen[-1].url.params
    assert q["codetocruiseid"] == "c1" and q["sessionkey"] == "sk-1" and q["resultno"] == "1_c1"

    # Close to sailing (balance date passed) the fare is paid in full.
    late = {"grades": [GRADES["grades"][0] | {"balancedue": (date.today() - timedelta(days=1)).isoformat()}]}
    full = await provider(router([], {"cruisecabingrades.pl": late})).price(inside.offer_ref)
    assert full.deposit_amount is None and full.balance_due is None

    # No cabins of the type left: the offer is gone.
    none = {"grades": [GRADES["grades"][2]]}
    with pytest.raises(OfferNotFound):
        await provider(router([], {"cruisecabingrades.pl": none})).price(inside.offer_ref)
    with pytest.raises(OfferNotFound):
        _decode("not-a-ref")


async def test_book_once_on_a_deposit_then_vouchers_and_cancel():
    seen: list[httpx.Request] = []
    redis = FakeRedis()
    answers = {"cruiseresults.pl": RESULTS, "cruisecabingrades.pl": GRADES,
               "basketadd.pl": {"basketkey": "bk-9"},
               "book.pl": {"bookingreference": "TT123456", "linereference": "SUN-77"},
               "cancelbooking.pl": {"status": "cancelled"}}
    p = provider(router(seen, answers), redis)
    priced = await p.price((await p.search(criteria()))[0].offer_ref)
    pax = [BookingPassenger(passenger_type="adult", given_name="Grace", family_name="Hopper",
                            date_of_birth=date(1980, 12, 9), gender="female"),
           BookingPassenger(passenger_type="adult", given_name="Alan", family_name="Turing",
                            date_of_birth=None, gender=None)]
    booked = await p.book(priced.offer_ref, pax, "grace@example.com", client_reference="FZ1", contact_phone="+44 1")
    assert booked.supplier_reference == "TT123456" and booked.meta["deposit"] == "200.00"
    basket = json.loads(next(r for r in seen if r.url.path.endswith("basketadd.pl")).content)
    assert basket["gradeno"] == "IB" and basket["sid"] == "52000" and basket["ratecode"] == "BEST"
    book = json.loads(next(r for r in seen if r.url.path.endswith("book.pl")).content)
    assert book["basketkey"] == "bk-9" and book["agentref"] == "FZ1" and book["paymenttype"] == "deposit"
    assert [g["lastname"] for g in book["passengers"]] == ["Hopper", "Turing"]
    assert book["passengers"][0]["gender"] == "F" and book["contact"]["email"] == "grace@example.com"

    # A retried job does not book twice.
    calls = len(seen)
    again = await p.book(priced.offer_ref, pax, "grace@example.com", client_reference="FZ1")
    assert again.supplier_reference == "TT123456" and len(seen) == calls

    vouchers = await p.ticket(booked.supplier_reference, booked.meta)
    assert vouchers.ticket_numbers == ["TT123456-1", "TT123456-2"]

    # Before the balance date the line keeps the deposit; after it, the whole fare; or what Traveltek says.
    before = await p.cancel("TT123456", booked.meta)
    assert before.cancelled and before.penalty_amount == Decimal("200.00") and before.refund_amount == Decimal("719.00")
    after = await p.cancel("TT123456", booked.meta | {"balance_due": (date.today() - timedelta(days=1)).isoformat()})
    assert after.refund_amount == 0
    answers["cancelbooking.pl"] = {"status": "cancelled", "cancellationcharge": "150.00"}
    told = await p.cancel("TT123456", booked.meta)
    assert told.penalty_amount == Decimal("150.00")


async def test_errors_and_configuration():
    with pytest.raises(SupplierUnavailable):
        await provider(router([], {}), secrets={}).search(criteria())
    refused = provider(lambda r: httpx.Response(401, json={"error": "invalid_client"}))
    with pytest.raises(SupplierUnavailable):
        await refused.search(criteria())
    down = provider(router([], {"cruiseresults.pl": httpx.Response(503, json={})}))
    with pytest.raises(SupplierUnavailable):
        await down.search(criteria())
    rejected = provider(router([], {"basketadd.pl": {"errors": [{"message": "Grade sold out"}]}}))
    spec = {"cid": "c1", "grade": "IB", "t": "919.00", "c": "GBP", "l": "BCN", "s": SAIL.isoformat(), "n": 7,
            "a": 2, "cabin": "Inside"}
    with pytest.raises(SupplierRejected, match="Grade sold out"):
        await rejected.book(_encode(spec), [BookingPassenger(passenger_type="adult", given_name="A",
                                                              family_name="B", date_of_birth=None, gender=None)],
                            "a@example.com", client_reference="FZ2")

    info = ADAPTERS["traveltek"]
    assert info.product == "cruise" and "traveltek" in PRODUCT_ADAPTERS
    assert {f.key for f in info.fields if f.secret} == {"username", "password"}
    built = build_product_provider("traveltek", "tt", FakeRedis(), SETTINGS, SECRETS)  # type: ignore[arg-type]
    assert isinstance(built, TraveltekProvider) and built.product == "cruise"
