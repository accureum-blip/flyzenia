"""Hotelbeds adapter against Hotelbeds-shaped JSON responses (APItude Booking API, hotel-api 1.0)."""

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.suppliers.base import BookingPassenger, OfferNotFound, SupplierRejected, SupplierUnavailable
from app.suppliers.hotelbeds import PHOTO_URL, HotelbedsProvider, _decode, occupancy, penalty_now, photos
from app.suppliers.products import ProductSearchCriteria
from app.suppliers.registry import ADAPTERS, build_product_provider

SECRETS = {"api_key": "key123", "secret": "sec456"}
START = date.today() + timedelta(days=40)
FUTURE = (datetime.now(UTC) + timedelta(days=30)).strftime("%Y-%m-%dT23:59:00+00:00")
PAST = (datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%dT23:59:00+00:00")


def rate(key: str, net: str, board: str = "BED AND BREAKFAST", policy_from: str = FUTURE, nrf: bool = False,
         taxes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    r: dict[str, Any] = {"rateKey": key, "rateClass": "NRF" if nrf else "NOR", "rateType": "BOOKABLE", "net": net,
                         "boardCode": "BB", "boardName": board, "rooms": 1, "adults": 2, "children": 0,
                         "cancellationPolicies": [{"amount": "60.00", "from": policy_from}],
                         "rateComments": "Check-in from 14:00. City tax payable at the hotel."}
    if taxes is not None:
        r["taxes"] = {"taxes": taxes, "allIncluded": all(t["included"] for t in taxes)}
    return r


def hotel(code: int = 6613, rates: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"code": code, "name": "HOTEL AVENIDA PALACE", "categoryCode": "4EST", "categoryName": "4 STARS",
            "destinationCode": "LIS", "destinationName": "Lisbon", "zoneName": "Baixa", "currency": "EUR",
            "rooms": [{"code": "DBL.ST", "name": "DOUBLE STANDARD",
                       "rates": rates or [rate("k1", "210.50"), rate("k2", "180.00", "ROOM ONLY", nrf=True)]}]}


BOOKING = {"booking": {"reference": "102-4567890", "clientReference": "FZABC123", "status": "CONFIRMED",
                       "currency": "EUR", "totalNet": 210.5,
                       "hotel": {"supplier": {"name": "HOTELBEDS SPAIN, S.L.U", "vatNumber": "ESB57218372"},
                                 "rooms": [{"paxes": [{"roomId": 1}, {"roomId": 1}],
                                            "rates": [{"cancellationPolicies": [{"amount": "60.00",
                                                                                 "from": FUTURE}]}]}]}}}


def provider(handler: Callable[[httpx.Request], httpx.Response], secrets: dict[str, str] | None = None
             ) -> HotelbedsProvider:
    return HotelbedsProvider("hb", {"base_url": "https://api.test.hotelbeds.com"},
                             SECRETS if secrets is None else secrets, transport=httpx.MockTransport(handler))


def criteria(**kw: Any) -> ProductSearchCriteria:
    return ProductSearchCriteria(**{"product": "hotel", "location": "LIS", "start_date": START,
                                    "end_date": START + timedelta(days=3), "adults": 2, **kw})


GUESTS = [BookingPassenger("adult", "Grace", "Hopper", None, "female"),
          BookingPassenger("adult", "Alan", "Turing", None, "male")]


async def test_search_signs_requests_and_maps_rooms_and_rates():
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        taxed = rate("k3", "300.00", taxes=[{"included": False, "amount": "12.00", "currency": "EUR"},
                                           {"included": True, "amount": "20.00", "currency": "EUR"}])
        return httpx.Response(200, json={"hotels": {"hotels": [hotel(), hotel(7000, [taxed])], "total": 2}})

    offers = await provider(handler).search(criteria())
    req = seen[0]
    assert req.url.path == "/hotel-api/1.0/hotels" and req.headers["Api-key"] == "key123"
    ts = [str(int(datetime.now(UTC).timestamp()) - d) for d in range(3)]
    assert req.headers["X-Signature"] in {hashlib.sha256(f"key123sec456{t}".encode()).hexdigest() for t in ts}
    body = json.loads(req.content)
    assert body["occupancies"] == [{"rooms": 1, "adults": 2, "children": 0}]
    assert body["destination"] == {"code": "LIS"} and body["stay"]["checkIn"] == START.isoformat()

    assert len(offers) == 3
    cheap = next(o for o in offers if o.total_amount == Decimal("180.00"))
    assert cheap.refundable is False and cheap.cancellation_policy.startswith("Non-refundable")
    flexible = next(o for o in offers if o.total_amount == Decimal("210.50"))
    assert flexible.refundable and flexible.cancellation_policy.startswith("Free cancellation until")
    assert flexible.name == "Hotel Avenida Palace" and flexible.currency == "EUR" and flexible.location == "LIS"
    assert flexible.details["hotel_id"] == "hotelbeds:6613" and flexible.details["stars"] == 4
    assert flexible.details["board"] == "Bed and breakfast" and "City tax" in flexible.details["rate_comments"]
    assert _decode(flexible.offer_ref)["k"] == "k1"
    taxed_offer = next(o for o in offers if o.total_amount == Decimal("300.00"))
    assert taxed_offer.taxes_amount == Decimal("20.00") and taxed_offer.details["pay_at_hotel"] == "12.00 EUR"


async def test_occupancy_rules_and_children():
    assert occupancy(4, 0, 2, []) == [{"rooms": 2, "adults": 2, "children": 0}]
    assert occupancy(2, 1, 1, [5]) == [{"rooms": 1, "adults": 2, "children": 1, "paxes": [{"type": "CH", "age": 5}]}]
    with pytest.raises(SupplierRejected):
        occupancy(3, 0, 2, [])

    def handler(req: httpx.Request) -> httpx.Response:
        assert json.loads(req.content)["occupancies"][0]["paxes"] == [{"type": "CH", "age": 8}]
        return httpx.Response(200, json={"hotels": {"hotels": []}})

    assert await provider(handler).search(criteria(children=1)) == []


async def test_price_rechecks_the_rate():
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/hotel-api/1.0/checkrates"
        assert json.loads(req.content) == {"rooms": [{"rateKey": "k1"}]}
        return httpx.Response(200, json={"hotel": hotel(rates=[rate("k1", "215.00")])})

    offers = await provider(lambda r: httpx.Response(200, json={"hotels": {"hotels": [hotel()]}})).search(criteria())
    fresh = await provider(handler).price(next(o for o in offers if _decode(o.offer_ref)["k"] == "k1").offer_ref)
    assert fresh.total_amount == Decimal("215.00") and fresh.guests == {"adult": 2}

    gone = provider(lambda r: httpx.Response(400, json={"error": {"code": "PRODUCT_ERROR",
                                                                  "message": "Insufficient allotment"}}))
    with pytest.raises(OfferNotFound, match="allotment"):
        await gone.price(offers[0].offer_ref)


async def test_book_sends_guests_and_keeps_the_voucher_wording():
    posted: list[dict[str, Any]] = []
    offer_ref = (await provider(lambda r: httpx.Response(200, json={"hotels": {"hotels": [hotel()]}}))
                 .search(criteria()))[0].offer_ref

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET" and req.url.path == "/hotel-api/1.0/bookings":
            assert req.url.params["filterType"] == "CREATION"
            return httpx.Response(200, json={"bookings": {"bookings": [], "total": 0}})
        assert req.method == "POST" and req.url.path == "/hotel-api/1.0/bookings"
        posted.append(json.loads(req.content))
        return httpx.Response(200, json=BOOKING)

    booking = await provider(handler).book(offer_ref, GUESTS, "grace@example.com", client_reference="FZABC123")
    body = posted[0]
    assert body["holder"] == {"name": "Grace", "surname": "Hopper"} and body["clientReference"] == "FZABC123"
    assert [(p["roomId"], p["type"], p["surname"]) for p in body["rooms"][0]["paxes"]] == [
        (1, "AD", "Hopper"), (1, "AD", "Turing")]
    assert booking.supplier_reference == "102-4567890" and booking.status == "confirmed"
    assert booking.meta["guests"] == 2 and booking.meta["currency"] == "EUR"
    assert booking.meta["voucher_note"].startswith("Payable through HOTELBEDS SPAIN, S.L.U, acting as agent")
    assert "ESB57218372" in booking.meta["voucher_note"] and "102-4567890" in booking.meta["voucher_note"]


async def test_book_is_idempotent_by_our_reference():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/hotel-api/1.0/bookings":
            assert req.method == "GET", "must not book twice"
            return httpx.Response(200, json={"bookings": {"bookings": [
                {"reference": "102-4567890", "clientReference": "FZABC123", "status": "CONFIRMED"}]}})
        assert req.url.path == "/hotel-api/1.0/bookings/102-4567890"
        return httpx.Response(200, json=BOOKING)

    from app.suppliers.hotelbeds import _encode
    booking = await provider(handler).book(_encode({"k": "k1", "r": 1}), GUESTS, "g@example.com",
                                           client_reference="FZABC123")
    assert booking.supplier_reference == "102-4567890" and booking.meta["guests"] == 2


async def test_vouchers_and_cancellation():
    def detail(status: str) -> Callable[[httpx.Request], httpx.Response]:
        return lambda r: httpx.Response(200, json={"booking": {**BOOKING["booking"], "status": status}})

    issued = await provider(detail("CONFIRMED")).ticket("102-4567890", {"guests": 2})
    assert issued.ticket_numbers == ["102-4567890-1", "102-4567890-2"] and issued.status == "ticketed"
    with pytest.raises(SupplierRejected):
        await provider(detail("CANCELLED")).ticket("102-4567890", {"guests": 2})

    def cancel(amount: str | None) -> Callable[[httpx.Request], httpx.Response]:
        def handler(req: httpx.Request) -> httpx.Response:
            assert req.method == "DELETE" and req.url.params["cancellationFlag"] == "CANCELLATION"
            hotel_part = {"cancellationAmount": amount} if amount is not None else {}
            return httpx.Response(200, json={"booking": {"reference": "102-4567890", "status": "CANCELLED",
                                                         "currency": "EUR", "totalNet": 210.5, "hotel": hotel_part}})
        return handler

    free = await provider(cancel(None)).cancel("102-4567890", {"cancellation_policies": [
        {"amount": "60.00", "from": FUTURE}]})
    assert free.cancelled and free.refund_amount == Decimal("210.5") and free.penalty_amount == 0
    late = await provider(cancel(None)).cancel("102-4567890", {"cancellation_policies": [
        {"amount": "60.00", "from": PAST}]})
    assert late.penalty_amount == Decimal("60.00") and late.refund_amount == Decimal("150.5")
    told = await provider(cancel("210.5")).cancel("102-4567890", {})
    assert told.refund_amount == 0 and told.penalty_amount == Decimal("210.5")
    assert penalty_now([{"amount": "10", "from": PAST}, {"amount": "50", "from": FUTURE}]) == Decimal("10")


async def test_errors_and_configuration():
    with pytest.raises(SupplierUnavailable, match="not configured"):
        await provider(lambda r: httpx.Response(200), secrets={}).check()
    with pytest.raises(SupplierUnavailable, match="refused"):
        await provider(lambda r: httpx.Response(401, json={"error": "Unauthorized"})).check()
    with pytest.raises(SupplierUnavailable, match="HTTP 503"):
        await provider(lambda r: httpx.Response(503, json={})).search(criteria())
    with pytest.raises(SupplierRejected):
        await provider(lambda r: httpx.Response(400, json={"error": {"code": "INVALID_DATA",
                                                                     "message": "bad"}})).search(criteria())
    ok = await provider(lambda r: httpx.Response(200, json={"status": "OK"})).check()
    assert "test" in ok

    info = ADAPTERS["hotelbeds"]
    assert info.product == "hotel"
    settings, secrets = info.split({"base_url": "https://api.test.hotelbeds.com", "api_key": "k", "secret": "s",
                                    "max_hotels": "20"})
    assert secrets == {"api_key": "k", "secret": "s"} and settings["max_hotels"] == 20
    assert isinstance(build_product_provider("hotelbeds", "hb", None, settings, secrets),  # type: ignore[arg-type]
                      HotelbedsProvider)


# ------------------------------------------------------------------ photos (Content API)
class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.ttl: dict[str, int | None] = {}

    async def mget(self, keys: list[str]) -> list[str | None]:
        return [self.data.get(k) for k in keys]

    async def exists(self, key: str) -> int:
        return int(key in self.data)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.data[key], self.ttl[key] = value, ex

    def pipeline(self, transaction: bool = True) -> "FakePipeline":
        return FakePipeline(self)


class FakePipeline:
    def __init__(self, redis: FakeRedis) -> None:
        self.redis = redis
        self.ops: list[tuple[str, str, int | None]] = []

    async def __aenter__(self) -> "FakePipeline":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.ops.append((key, value, ex))

    async def execute(self) -> None:
        for key, value, ex in self.ops:
            await self.redis.set(key, value, ex)


CONTENT = {"hotels": [{"code": 6613, "images": [
    {"imageTypeCode": "HAB", "path": "00/006613/006613a_hb_ro_001.jpg", "order": 1, "visualOrder": 1},
    {"imageTypeCode": "GEN", "path": "00/006613/006613a_hb_a_002.jpg", "order": 2, "visualOrder": 2},
    {"imageTypeCode": "GEN", "path": "00/006613/006613a_hb_a_001.jpg", "order": 1, "visualOrder": 1},
]}]}


def content_provider(handler: Callable[[httpx.Request], httpx.Response], redis: FakeRedis) -> HotelbedsProvider:
    return HotelbedsProvider("hb", {"base_url": "https://api.test.hotelbeds.com"}, SECRETS,
                             transport=httpx.MockTransport(handler), redis=redis)  # type: ignore[arg-type]


def test_photo_order_puts_the_general_view_first():
    urls = photos(CONTENT["hotels"][0]["images"])
    assert urls == [PHOTO_URL + "00/006613/006613a_hb_a_001.jpg", PHOTO_URL + "00/006613/006613a_hb_a_002.jpg",
                    PHOTO_URL + "00/006613/006613a_hb_ro_001.jpg"]
    assert photos([]) == [] and photos([{"imageTypeCode": "GEN"}]) == []


async def test_search_adds_hotel_photos_once_and_caches_them():
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path.startswith("/hotel-content-api/"):
            return httpx.Response(200, json=CONTENT)
        return httpx.Response(200, json={"hotels": {"hotels": [hotel(), hotel(7000)], "total": 2}})

    redis = FakeRedis()
    offers = await content_provider(handler, redis).search(criteria())
    content = [r for r in seen if r.url.path == "/hotel-content-api/1.0/hotels"]
    assert len(content) == 1 and content[0].method == "GET" and content[0].headers["Api-key"] == "key123"
    assert content[0].url.params["codes"] == "6613,7000" and content[0].url.params["fields"] == "code,images"
    avenida = [o for o in offers if o.details["hotel_id"] == "hotelbeds:6613"]
    assert avenida and all(o.details["image"] == PHOTO_URL + "00/006613/006613a_hb_a_001.jpg" for o in avenida)
    assert len(avenida[0].details["images"]) == 3
    # Hotelbeds has no photos for 7000: no image, remembered for a day only.
    other = [o for o in offers if o.details["hotel_id"] == "hotelbeds:7000"]
    assert other and all("image" not in o.details for o in other)
    assert redis.ttl["hotelbeds:content:https://api.test.hotelbeds.com:7000"] == 86400
    assert redis.ttl["hotelbeds:content:https://api.test.hotelbeds.com:6613"] == 30 * 86400

    # The next search uses the cache, and so does the price check.
    seen.clear()
    again = await content_provider(handler, redis).search(criteria())
    assert [r.url.path for r in seen] == ["/hotel-api/1.0/hotels"]
    assert next(o for o in again if o.details["hotel_id"] == "hotelbeds:6613").details["image"].endswith("_001.jpg")

    def checkrates(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"hotel": hotel(rates=[rate("k1", "210.50")])})

    seen.clear()
    priced = await content_provider(checkrates, redis).price(avenida[0].offer_ref)
    assert priced.details["image"].endswith("_001.jpg") and [r.url.path for r in seen] == ["/hotel-api/1.0/checkrates"]


async def test_search_goes_on_without_photos_when_the_content_api_fails():
    calls = {"content": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.startswith("/hotel-content-api/"):
            calls["content"] += 1
            return httpx.Response(403, json={"error": {"code": "QUOTA", "message": "Quota exceeded"}})
        return httpx.Response(200, json={"hotels": {"hotels": [hotel()], "total": 1}})

    redis = FakeRedis()
    offers = await content_provider(handler, redis).search(criteria())
    assert offers and all("image" not in o.details for o in offers)
    # Paused for a while rather than asking again on every search.
    assert await content_provider(handler, redis).search(criteria())
    assert calls["content"] == 1


async def test_photos_stay_off_the_booking():
    from app.modules.products.service import INTERNAL_FACTS
    assert {"image", "images", "hotel_id"} <= INTERNAL_FACTS
