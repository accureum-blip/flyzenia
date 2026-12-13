"""Duffel adapter against Duffel-shaped JSON responses (API v2)."""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.suppliers.base import (
    BookingPassenger,
    FlightSearchCriteria,
    OfferNotFound,
    SelectedService,
    SupplierPending,
    SupplierRejected,
    SupplierUnavailable,
)
from app.suppliers.duffel import DuffelProvider, _decode_ref, _minutes
from app.suppliers.registry import ADAPTERS, build_provider

TOKEN = "duffel_test_abc"


def segment(num: str, origin: str, dest: str, dep: str, arr: str, checked: int = 1) -> dict[str, Any]:
    return {
        "id": f"seg_{num}", "origin": {"iata_code": origin}, "destination": {"iata_code": dest},
        "departing_at": dep, "arriving_at": arr,
        "marketing_carrier": {"iata_code": "ZZ", "name": "Duffel Airways"},
        "marketing_carrier_flight_number": num, "aircraft": {"name": "Airbus A320"},
        "passengers": [{"passenger_id": "pas_1", "cabin_class": "economy",
                        "baggages": [{"type": "checked", "quantity": checked}, {"type": "carry_on", "quantity": 1}]}],
    }


def offer(offer_id: str = "off_1", total: str = "250.00", infants: bool = False,
          instant: bool = False) -> dict[str, Any]:
    passengers = [{"id": "pas_1", "type": "adult"}]
    if infants:
        passengers.append({"id": "pas_2", "type": "infant_without_seat", "age": 1})
    return {
        "id": offer_id, "total_amount": total, "total_currency": "GBP", "tax_amount": "40.00",
        "expires_at": "2030-06-01T12:00:00Z", "owner": {"iata_code": "ZZ", "name": "Duffel Airways"},
        "passengers": passengers,
        "conditions": {"refund_before_departure": {"allowed": True, "penalty_amount": "50.00"},
                       "change_before_departure": {"allowed": False}},
        "payment_requirements": {"requires_instant_payment": instant},
        "slices": [{
            "origin": {"iata_code": "LHR"}, "destination": {"iata_code": "JFK"}, "duration": "PT10H35M",
            "fare_brand_name": "Basic",
            "segments": [segment("101", "LHR", "DUB", "2030-06-07T08:00:00", "2030-06-07T09:20:00"),
                         segment("202", "DUB", "JFK", "2030-06-07T11:00:00", "2030-06-07T13:35:00", checked=0)],
        }],
    }


def order(state: str = "held", order_id: str = "ord_1") -> dict[str, Any]:
    o: dict[str, Any] = {
        "id": order_id, "booking_reference": "RZPNX8", "total_amount": "250.00", "total_currency": "GBP",
        "type": "hold" if state == "held" else "instant", "live_mode": False, "documents": [],
        "metadata": {"client_reference": "FZ-000123"}, "cancelled_at": None,
        "payment_status": {"awaiting_payment": state == "held", "payment_required_by": "2099-01-01T00:00:00Z"},
    }
    if state == "ticketed":
        o["documents"] = [{"type": "electronic_ticket", "unique_identifier": "1234567890123"}]
    if state == "cancelled":
        o["cancelled_at"] = "2030-01-01T00:00:00Z"
    return o


Handler = Callable[[httpx.Request], httpx.Response]


def provider(handler: Handler, **settings: Any) -> tuple[DuffelProvider, list[httpx.Request]]:
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    p = DuffelProvider("duffel_test", settings, {"access_token": TOKEN}, transport=httpx.MockTransport(record))
    return p, calls


def ok(data: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json={"data": data})


def body(request: httpx.Request) -> dict[str, Any]:
    return json.loads(request.content)["data"]  # type: ignore[no-any-return]


ADULT = BookingPassenger(passenger_type="adult", given_name="Ada", family_name="Lovelace",
                         date_of_birth=date(1990, 12, 10), gender="female", document_number="P123",
                         document_expiry=date(2032, 1, 1), nationality="gb")
INFANT = BookingPassenger(passenger_type="infant", given_name="Tom", family_name="Lovelace",
                          date_of_birth=date(2029, 9, 1), gender="male")


def search_criteria(**kw: Any) -> FlightSearchCriteria:
    return FlightSearchCriteria(origin="LHR", destination="JFK", departure_date=date(2030, 6, 7),
                                return_date=kw.pop("return_date", None), adults=1, **kw)


async def test_search_sends_offer_request_and_normalises_offers():
    def handler(r: httpx.Request) -> httpx.Response:
        return ok({"id": "orq_1", "offers": [offer("off_2", "300.00"), offer("off_1", "250.00"), {"id": "off_bad"}]},
                  201)

    p, calls = provider(handler, max_connections=1)
    offers = await p.search(search_criteria(children=1, infants=1, cabin="business",
                                            return_date=date(2030, 6, 14)))
    req = calls[0]
    assert req.method == "POST" and req.url.path == "/air/offer_requests"
    assert req.url.params["return_offers"] == "true"
    assert req.headers["Authorization"] == f"Bearer {TOKEN}" and req.headers["Duffel-Version"] == "v2"
    sent = body(req)
    assert sent["cabin_class"] == "business" and sent["max_connections"] == 1
    assert [s["origin"] for s in sent["slices"]] == ["LHR", "JFK"]
    assert sent["passengers"] == [{"type": "adult"}, {"age": 8}, {"age": 1}]

    assert [o.total_amount for o in offers] == [Decimal("250.00"), Decimal("300.00")]   # malformed one skipped
    best = offers[0]
    assert best.currency == "GBP" and best.taxes_amount == Decimal("40.00") and best.validating_carrier == "ZZ"
    j = best.journeys[0]
    assert j.duration_minutes == 635 and [s.flight_number for s in j.segments] == ["ZZ101", "ZZ202"]
    assert j.segments[0].departure_at == datetime(2030, 6, 7, 8, 0, tzinfo=UTC)
    assert best.fare.brand == "Basic" and best.fare.refundable and best.fare.cancel_penalty == Decimal("50.00")
    assert best.fare.change_penalty is None and best.fare.checked_bags == 0 and best.fare.cabin_bags == 1
    assert _decode_ref(best.offer_ref)["o"] == "off_1"


async def test_errors_map_to_supplier_errors():
    p, _ = provider(lambda r: httpx.Response(401, json={"errors": [{"code": "unauthorized", "message": "no"}]}))
    with pytest.raises(SupplierUnavailable):
        await p.search(search_criteria())
    p, _ = provider(lambda r: httpx.Response(503, text="down"))
    with pytest.raises(SupplierUnavailable):
        await p.search(search_criteria())
    p, _ = provider(lambda r: httpx.Response(422, json={"errors": [{"code": "validation_error",
                                                                     "message": "Origin is invalid"}]}))
    with pytest.raises(SupplierRejected, match="Origin is invalid"):
        await p.search(search_criteria())
    no_token = DuffelProvider("d", {}, {})
    with pytest.raises(SupplierUnavailable, match="not configured"):
        await no_token.search(search_criteria())


async def test_price_refreshes_offer_and_gone_offer_is_not_found():
    p, calls = provider(lambda r: ok(offer("off_1", "260.00")))
    ref = (await provider(lambda r: ok({"offers": [offer()]}))[0].search(search_criteria()))[0].offer_ref
    priced = await p.price(ref)
    assert calls[0].url.path == "/air/offers/off_1" and priced.total_amount == Decimal("260.00")

    p, _ = provider(lambda r: httpx.Response(404, json={"errors": [{"code": "not_found", "message": "gone"}]}))
    with pytest.raises(OfferNotFound):
        await p.price(ref)
    with pytest.raises(OfferNotFound):
        await p.price("garbage")


async def _ref(total: str = "250.00", **kw: Any) -> str:
    return (await provider(lambda r: ok({"offers": [offer(total=total, **kw)]}))[0].search(search_criteria()))[0].offer_ref


async def test_book_creates_hold_order_with_passengers_and_reference():
    ref = await _ref(infants=True)

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET" and r.url.path == "/air/orders":
            return ok([])
        if r.url.path.startswith("/air/offers/"):
            return ok(offer(infants=True))
        return ok(order("held"), 201)

    p, calls = provider(handler)
    booking = await p.book(ref, [ADULT, INFANT], "ada@example.com", "FZ-000123", "+447700900123")
    sent = body(calls[-1])
    assert sent["type"] == "hold" and sent["selected_offers"] == ["off_1"] and "payments" not in sent
    assert sent["metadata"] == {"client_reference": "FZ-000123"}
    adult, infant = sent["passengers"]
    assert adult["id"] == "pas_1" and adult["gender"] == "f" and adult["title"] == "ms"
    assert adult["born_on"] == "1990-12-10" and adult["infant_passenger_id"] == "pas_2"
    assert adult["identity_documents"][0] == {"type": "passport", "unique_identifier": "P123",
                                              "issuing_country_code": "GB", "expires_on": "2032-01-01"}
    assert infant["id"] == "pas_2" and infant["phone_number"] == "+447700900123"
    assert booking.status == "confirmed" and booking.supplier_reference == "RZPNX8"
    assert booking.meta["order_id"] == "ord_1" and booking.meta["awaiting_payment"]


async def test_book_instant_pays_from_balance():
    ref = await _ref(instant=True)

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET" and r.url.path == "/air/orders":
            return ok([])
        if r.url.path.startswith("/air/offers/"):
            return ok(offer(instant=True))
        return ok(order("ticketed"), 201)

    p, calls = provider(handler)
    booking = await p.book(ref, [ADULT], "a@example.com", "FZ-000123", "+447700900123")
    sent = body(calls[-1])
    assert sent["type"] == "instant"
    assert sent["payments"] == [{"type": "balance", "currency": "GBP", "amount": "250.00"}]
    assert booking.status == "ticketed" and booking.ticket_numbers == ["1234567890123"]


async def test_book_rejects_price_increase_and_bad_passengers():
    ref = await _ref()

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET" and r.url.path == "/air/orders":
            return ok([])
        return ok(offer(total="275.00"))

    p, calls = provider(handler)
    with pytest.raises(SupplierRejected, match="fare increased"):
        await p.book(ref, [ADULT], "a@example.com", "FZ-1", "+447700900123")
    assert all(c.method == "GET" for c in calls)                          # nothing was booked

    p, _ = provider(lambda r: ok([]) if r.url.path == "/air/orders" else ok(offer()))
    with pytest.raises(SupplierRejected, match="phone"):
        await p.book(ref, [ADULT], "a@example.com", "FZ-1", None)
    no_gender = BookingPassenger(passenger_type="adult", given_name="A", family_name="B",
                                 date_of_birth=date(1990, 1, 1), gender=None)
    with pytest.raises(SupplierRejected, match="gender"):
        await p.book(ref, [no_gender], "a@example.com", "FZ-1", "+447700900123")
    with pytest.raises(SupplierRejected, match="do not match"):
        await p.book(ref, [ADULT, ADULT], "a@example.com", "FZ-1", "+447700900123")


async def test_book_is_idempotent_by_client_reference():
    p, calls = provider(lambda r: ok([order("held")]))
    booking = await p.book(await _ref(), [ADULT], "a@example.com", "FZ-000123", "+447700900123")
    assert booking.supplier_reference == "RZPNX8" and len(calls) == 1


async def test_ticket_pays_hold_and_returns_ticket_numbers():
    state = {"paid": False}

    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/air/payments":
            state["paid"] = True
            return ok({"id": "pay_1"}, 201)
        return ok(order("ticketed" if state["paid"] else "held"))

    p, calls = provider(handler)
    booking = await p.ticket("RZPNX8", {"order_id": "ord_1"})
    pay = next(c for c in calls if c.url.path == "/air/payments")
    assert body(pay) == {"order_id": "ord_1", "payment": {"type": "balance", "currency": "GBP", "amount": "250.00"}}
    assert booking.status == "ticketed" and booking.ticket_numbers == ["1234567890123"]


async def test_ticket_pending_already_ticketed_and_expired_hold():
    p, calls = provider(lambda r: ok(order("ticketed")))
    assert (await p.ticket("R", {"order_id": "ord_1"})).status == "ticketed" and len(calls) == 1

    p, _ = provider(lambda r: ok({"id": "pay_1"}) if r.url.path == "/air/payments"
                    else ok({**order("held"), "payment_status": {"awaiting_payment": False}}))
    with pytest.raises(SupplierPending):
        await p.ticket("R", {"order_id": "ord_1"})

    expired = order("held")
    expired["payment_status"]["payment_required_by"] = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    p, _ = provider(lambda r: ok(expired))
    with pytest.raises(SupplierRejected, match="hold expired"):
        await p.ticket("R", {"order_id": "ord_1"})
    with pytest.raises(SupplierRejected, match="no Duffel order id"):
        await p.ticket("R", {})


async def test_cancel_quotes_and_confirms():
    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/air/order_cancellations":
            return ok({"id": "ore_1", "refund_amount": "200.00", "refund_currency": "GBP"}, 201)
        if r.url.path.endswith("/actions/confirm"):
            return ok({"id": "ore_1", "refund_amount": "200.00", "refund_currency": "GBP",
                       "confirmed_at": "2030-01-01T00:00:00Z"})
        return ok(order("ticketed"))

    p, calls = provider(handler)
    result = await p.cancel("RZPNX8", {"order_id": "ord_1"})
    assert body(calls[1]) == {"order_id": "ord_1"} and calls[2].url.path == "/air/order_cancellations/ore_1/actions/confirm"
    assert result.cancelled and result.refund_amount == Decimal("200.00") and result.penalty_amount == Decimal("50.00")

    p, calls = provider(lambda r: ok(order("cancelled")))
    result = await p.cancel("RZPNX8", {"order_id": "ord_1"})
    assert result.cancelled and len(calls) == 1


async def test_check_reports_mode():
    p, calls = provider(lambda r: ok([{"iata_code": "ZZ"}]))
    assert "test mode" in await p.check() and calls[0].url.path == "/air/airlines"


def test_duration_and_catalogue():
    assert _minutes("PT10H35M") == 635 and _minutes("P1DT2H") == 1560 and _minutes("") is None
    info = ADAPTERS["duffel"]
    settings, secrets = info.split({"access_token": TOKEN, "order_type": "instant", "max_connections": "0",
                                    "base_url": "https://api.duffel.com", "junk": "x"})
    assert secrets == {"access_token": TOKEN}
    assert settings == {"order_type": "instant", "max_connections": 0, "base_url": "https://api.duffel.com"}
    built = build_provider("duffel", "duffel_live", None, settings, secrets)  # type: ignore[arg-type]
    assert isinstance(built, DuffelProvider) and built.order_type == "instant" and built.max_connections == 0


# ------------------------------------------------------------------ extras
BAG = {"id": "ase_bag", "type": "baggage", "total_amount": "30.00", "total_currency": "GBP", "maximum_quantity": 2,
       "passenger_ids": ["pas_1"], "segment_ids": ["seg_101", "seg_202"],
       "metadata": {"type": "checked", "maximum_weight_kg": 23}}
SEAT_MAP = [{
    "id": "sea_1", "segment_id": "seg_101", "slice_id": "sli_1",
    "cabins": [{"cabin_class": "economy", "rows": [
        {"sections": [
            {"elements": [{"type": "seat", "designator": "1A",
                           "available_services": [{"id": "ase_seat_1a", "passenger_id": "pas_1",
                                                   "total_amount": "12.00", "total_currency": "GBP"}]},
                          {"type": "seat", "designator": "1B", "available_services": []}]},
            {"elements": [{"type": "empty"}, {"type": "seat", "designator": "1C", "available_services": [
                {"id": "ase_seat_1c", "passenger_id": "pas_1", "total_amount": "0.00", "total_currency": "GBP"}]}]},
        ]},
        {"sections": [{"elements": [{"type": "lavatory"}]}]},
    ]}],
}]


def with_services(o: dict[str, Any]) -> dict[str, Any]:
    return {**o, "available_services": [BAG]}


async def test_extras_lists_bags_and_seat_maps():
    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/air/seat_maps":
            assert r.url.params["offer_id"] == "off_1"
            return ok(SEAT_MAP)
        assert r.url.params["return_available_services"] == "true"
        return ok(with_services(offer()))

    p, _ = provider(handler)
    extras = await p.extras(await _ref())
    bags = [s for s in extras.services if s.kind == "bag"]
    assert len(bags) == 1 and bags[0].description == "Checked bag up to 23 kg" and bags[0].max_quantity == 2
    assert bags[0].journey_index == 0 and bags[0].passenger_type == "adult" and bags[0].passenger_number == 1
    seats = {s.seat: s for s in extras.services if s.kind == "seat"}
    assert set(seats) == {"1A", "1C"} and seats["1A"].amount == Decimal("12.00")
    assert seats["1A"].journey_index == 0 and seats["1A"].segment_index == 0
    assert len(extras.seat_maps) == 1
    assert extras.seat_maps[0].rows == [["1A", "1B", None, None, "1C"]]   # aisle + empty slot; lavatory row dropped


async def test_extras_without_seat_maps_still_lists_bags():
    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/air/seat_maps":
            return httpx.Response(422, json={"errors": [{"code": "unsupported", "message": "no seat maps"}]})
        return ok(with_services(offer()))

    p, _ = provider(handler)
    extras = await p.extras(await _ref())
    assert [s.kind for s in extras.services] == ["bag"] and extras.seat_maps == []


async def test_book_with_extras_is_an_instant_order_paying_for_them():
    ref = await _ref()
    chosen = [SelectedService(id="ase_bag", kind="bag", quantity=2, amount=Decimal("30.00"), currency="GBP"),
              SelectedService(id="ase_seat_1a", kind="seat", quantity=1, amount=Decimal("12.00"), currency="GBP")]

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET" and r.url.path == "/air/orders":
            return ok([])
        if r.url.path.startswith("/air/offers/"):
            return ok(with_services(offer()))
        return ok(order("ticketed"), 201)

    p, calls = provider(handler)          # hold mode by default, but extras need an instant order
    await p.book(ref, [ADULT], "a@example.com", "FZ-000123", "+447700900123", services=chosen)
    sent = body(calls[-1])
    assert sent["type"] == "instant"
    assert sent["services"] == [{"id": "ase_bag", "quantity": 2}, {"id": "ase_seat_1a", "quantity": 1}]
    assert sent["payments"] == [{"type": "balance", "currency": "GBP", "amount": "322.00"}]   # 250 + 60 + 12


async def test_book_rejects_dearer_or_missing_bag():
    ref = await _ref()
    dear = [SelectedService(id="ase_bag", kind="bag", quantity=1, amount=Decimal("20.00"), currency="GBP")]
    gone = [SelectedService(id="ase_other", kind="bag", quantity=1, amount=Decimal("30.00"), currency="GBP")]

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET" and r.url.path == "/air/orders":
            return ok([])
        return ok(with_services(offer()))

    p, calls = provider(handler)
    with pytest.raises(SupplierRejected, match="bag price increased"):
        await p.book(ref, [ADULT], "a@example.com", "FZ-1", "+447700900123", services=dear)
    with pytest.raises(SupplierRejected, match="no longer available"):
        await p.book(ref, [ADULT], "a@example.com", "FZ-1", "+447700900123", services=gone)
    assert all(c.method == "GET" for c in calls)


# --------------------------------------------------------- schedule changes
WEBHOOK_SECRET = "whsec_test"


def duffel_signed(event: dict[str, Any], secret: str = WEBHOOK_SECRET, ts: int | None = None,
                  ) -> tuple[bytes, dict[str, str]]:
    import hashlib
    import hmac
    import time

    raw = json.dumps(event).encode()
    t = ts or int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
    return raw, {"X-Duffel-Signature": f"t={t},v1={sig}"}


def aic(action_taken: str | None = None) -> dict[str, Any]:
    removed = offer()["slices"]
    added = json.loads(json.dumps(removed).replace("2030-06-07T08:00:00", "2030-06-07T09:30:00")
                       .replace("2030-06-07T09:20:00", "2030-06-07T10:50:00"))
    return {"id": "aic_1", "order_id": "ord_1", "removed": removed, "added": added, "action_taken": action_taken,
            "available_actions": ["accept", "cancel", "change"]}


def hooked(handler: Handler) -> tuple[DuffelProvider, list[httpx.Request]]:
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    p = DuffelProvider("duffel_test", {}, {"access_token": TOKEN, "webhook_secret": WEBHOOK_SECRET},
                       transport=httpx.MockTransport(record))
    return p, calls


def test_webhook_signature_and_change_parsing():
    import time

    from app.suppliers.base import WebhookRejected

    p, _ = hooked(lambda r: ok({}))
    raw, headers = duffel_signed({"id": "wev_1", "type": "order.airline_initiated_change_detected",
                                  "live_mode": False, "data": {"object": aic()}})
    event = p.parse_webhook(headers, raw)
    assert event.id == "wev_1" and event.order_ref == "ord_1" and event.change is not None
    change = event.change
    assert change.status == "pending" and change.actions == ["accept", "cancel", "change"]
    assert change.removed[0].departure_at.hour == 8 and change.added[0].departure_at.hour == 9

    raw, headers = duffel_signed({"id": "wev_2", "type": "order.updated", "data": {"object": {"id": "ord_9"}}})
    event = p.parse_webhook(headers, raw)
    assert event.change is None and event.order_ref == "ord_9"

    for bad in (duffel_signed({"id": "x", "type": "t"}, secret="nope"),
                duffel_signed({"id": "x", "type": "t"}, ts=int(time.time()) - 3600),
                (b"{}", {})):
        with pytest.raises(WebhookRejected):
            p.parse_webhook(bad[1], bad[0])
    no_secret = DuffelProvider("d", {}, {"access_token": TOKEN})
    with pytest.raises(WebhookRejected, match="no webhook secret"):
        no_secret.parse_webhook(*reversed(duffel_signed({"id": "x", "type": "t"})))


async def test_schedule_changes_accept_and_itinerary():
    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/air/airline_initiated_changes":
            assert r.url.params["order_id"] == "ord_1"
            return ok([aic()])
        if r.url.path == "/air/airline_initiated_changes/aic_1/actions/accept":
            assert r.method == "POST"
            return ok(aic("accepted"))
        assert r.url.path == "/air/orders/ord_1"
        return ok({**order("ticketed"), "slices": aic()["added"]})

    p, _ = hooked(handler)
    [change] = await p.schedule_changes("RZPNX8", {"order_id": "ord_1"})
    assert change.id == "aic_1" and change.status == "pending"
    assert (await p.accept_change("aic_1")).status == "accepted"
    [journey] = await p.itinerary("RZPNX8", {"order_id": "ord_1"})
    assert journey.departure_at.hour == 9 and journey.segments[0].flight_number == "ZZ101"
