"""CarTrawler adapter against OTA-shaped JSON answers (OTA_VehAvailRateRS, VehRateRuleRS, VehResRS, VehCancelRS)."""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.suppliers.base import BookingPassenger, OfferNotFound, SupplierRejected, SupplierUnavailable
from app.suppliers.cartrawler import CarTrawlerProvider, _decode
from app.suppliers.products import ProductSearchCriteria
from app.suppliers.registry import ADAPTERS, build_product_provider

URL = "https://ota.test.example/cartrawlerota/json"
SETTINGS = {"base_url": URL, "target": "Test", "currency": "EUR", "country": "IE"}
START = date.today() + timedelta(days=30)


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.data.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.data[key] = value


def avail(name: str, ref: str, total: str, gear: str = "Manual") -> dict[str, Any]:
    return {"VehAvailCore": {
        "@Status": "Available",
        "Vehicle": {"@AirConditionInd": "true", "@TransmissionType": gear, "@PassengerQuantity": "5",
                    "@BaggageQuantity": "2", "VehMakeModel": {"@Name": name, "@Code": "CDMR"},
                    "PictureURL": "https://img.example/golf.png"},
        "RentalRate": [{"RateDistance": {"@Unlimited": "true"}}],
        "TotalCharge": {"@RateTotalAmount": total, "@EstimatedTotalAmount": total, "@CurrencyCode": "EUR"},
        "TPA_Extensions": {"RefID": {"@Type": "16", "@ID": ref, "@ID_Context": "CARTRAWLER",
                                     "@DateTime": "2026-12-13T10:00:00Z"}, "FuelPolicy": {"@Type": "FULLFULL"}}}}


AVAIL_RS = {"OTA_VehAvailRateRS": {"@Version": "1.005", "Success": {}, "VehAvailRSCore": {"VehVendorAvails": [
    {"Vendor": {"@Code": "ZE", "@CompanyShortName": "Hertz"},
     "Info": {"LocationDetails": {"@Name": "Faro Airport, Arrivals hall"}},
     "VehAvails": [avail("VW Golf or similar", "r1", "212.40"), avail("Fiat 500 or similar", "r2", "150.00"),
                   {"VehAvailCore": {"@Status": "OnRequest"}}]},
    {"Vendor": {"@Code": "ZR", "@CompanyShortName": "Avis"},
     "VehAvails": {"VehAvail": [avail("Toyota RAV4 or similar", "r3", "330.10", "Automatic")]}},
]}}}


def provider(handler: Callable[[httpx.Request], httpx.Response], redis: FakeRedis | None = None,
             secrets: dict[str, str] | None = None) -> CarTrawlerProvider:
    return CarTrawlerProvider("ct", SETTINGS, {"client_id": "123456"} if secrets is None else secrets,
                              redis or FakeRedis(), transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def criteria(**kw: Any) -> ProductSearchCriteria:
    return ProductSearchCriteria(**{"product": "car", "location": "FAO", "start_date": START,
                                    "end_date": START + timedelta(days=5), "adults": 2, **kw})


DRIVER = [BookingPassenger("adult", "Grace", "Hopper", None, "female"),
          BookingPassenger("adult", "Alan", "Turing", None, "male")]


async def test_search_sends_one_way_request_and_maps_cars():
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json=AVAIL_RS)

    offers = await provider(handler).search(criteria(end_location="LIS", start_time=time(9, 30), driver_age=23))
    req = seen[0]
    assert req.url.params["type"] == "OTA_VehAvailRateRQ"
    body = json.loads(req.content)["OTA_VehAvailRateRQ"]
    assert body["POS"]["Source"][0]["RequestorID"] == {"@Type": "16", "@ID": "123456", "@ID_Context": "CARTRAWLER"}
    assert body["@Target"] == "Test" and body["POS"]["Source"][0]["@ISOCurrency"] == "EUR"
    core = body["VehAvailRQCore"]
    assert core["VehRentalCore"]["PickUpLocation"]["@LocationCode"] == "FAO"
    assert core["VehRentalCore"]["ReturnLocation"]["@LocationCode"] == "LIS"
    assert core["VehRentalCore"]["@PickUpDateTime"] == f"{START.isoformat()}T09:30:00"
    assert core["DriverType"] == {"@Age": 23}
    assert body["VehAvailRQInfo"]["Customer"]["Primary"]["CitizenCountryName"] == {"@Code": "IE"}

    assert [o.name for o in offers] == ["Fiat 500 or similar", "VW Golf or similar", "Toyota RAV4 or similar"]
    golf = offers[1]
    assert golf.total_amount == Decimal("212.40") and golf.currency == "EUR" and golf.product == "car"
    assert golf.location == "FAO" and golf.end_location == "LIS" and golf.drop_off == "LIS"
    assert golf.start_at == datetime.combine(START, time(9, 30), UTC)
    assert golf.details["supplier"] == "Hertz" and golf.details["pick_up"] == "Faro Airport, Arrivals hall"
    assert golf.details["fuel"] == "FULLFULL" and golf.details["seats"] == "5"
    assert {"Manual", "Air conditioning", "Unlimited mileage", "Free cancellation"} <= set(golf.features)
    assert golf.refundable and "Free cancellation until" in golf.cancellation_policy
    assert _decode(golf.offer_ref)["ref"] == "r1" and offers[2].category.startswith("Avis · Automatic")


async def test_price_rechecks_and_errors_mean_gone():
    offer = (await provider(lambda r: httpx.Response(200, json=AVAIL_RS)).search(criteria()))[0]

    def rule(req: httpx.Request) -> httpx.Response:
        assert req.url.params["type"] == "OTA_VehRateRuleRQ"
        ref = json.loads(req.content)["OTA_VehRateRuleRQ"]["Reference"]
        assert ref["@ID"] == "r2" and ref["@DateTime"] == "2026-12-13T10:00:00Z"
        return httpx.Response(200, json={"OTA_VehRateRuleRS": {"Success": {}, "VehRentalCore": {},
                                         "RentalRate": {"TotalCharge": {"@EstimatedTotalAmount": "155.00",
                                                                         "@CurrencyCode": "EUR"}}}})

    fresh = await provider(rule).price(offer.offer_ref)
    assert fresh.total_amount == Decimal("155.00") and fresh.name == offer.name

    gone = provider(lambda r: httpx.Response(200, json={"OTA_VehRateRuleRS": {"Errors": {"Error": [
        {"@Type": "1", "@ShortText": "Reference expired"}]}}}))
    with pytest.raises(OfferNotFound, match="Reference expired"):
        await gone.price(offer.offer_ref)


async def test_book_once_then_vouchers_and_cancel():
    redis = FakeRedis()
    offer = (await provider(lambda r: httpx.Response(200, json=AVAIL_RS)).search(criteria()))[0]
    calls: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(json.loads(req.content))
        return httpx.Response(200, json={"OTA_VehResRS": {"Success": {}, "VehResRSCore": {"VehReservation": {
            "VehSegmentCore": {"ConfID": [{"@Type": "14", "@ID": "IE123456789"}, {"@Type": "16", "@ID": "x"}]}}}}})

    p = provider(handler, redis)
    booking = await p.book(offer.offer_ref, DRIVER, "grace@example.com", client_reference="FZCAR001",
                           contact_phone="+353 1 555 0100")
    again = await p.book(offer.offer_ref, DRIVER, "grace@example.com", client_reference="FZCAR001")
    assert len(calls) == 1 and booking.supplier_reference == again.supplier_reference == "IE123456789"
    rq = calls[0]["OTA_VehResRQ"]
    primary = rq["VehResRQCore"]["Customer"]["Primary"]
    assert primary["PersonName"] == {"GivenName": "Grace", "Surname": "Hopper"}
    assert primary["Telephone"]["@PhoneNumber"] == "+353 1 555 0100"
    assert rq["VehResRQInfo"]["Reference"]["@ID"] == "r2"
    assert rq["VehResRQInfo"]["TPA_Extensions"]["ClientReference"] == "FZCAR001"

    vouchers = await p.ticket(booking.supplier_reference, booking.meta)
    assert vouchers.ticket_numbers == ["IE123456789-1", "IE123456789-2"]

    def cancel(req: httpx.Request) -> httpx.Response:
        core = json.loads(req.content)["OTA_VehCancelRQ"]["VehCancelRQCore"]
        assert core["UniqueID"]["@ID"] == "IE123456789" and core["PersonName"]["Surname"] == "Hopper"
        return httpx.Response(200, json={"OTA_VehCancelRS": {"Success": {},
                                                             "VehCancelRSCore": {"@CancelStatus": "Cancelled"}}})

    early = await provider(cancel).cancel("IE123456789", booking.meta)
    assert early.cancelled and early.refund_amount == Decimal("150.00") and early.penalty_amount == 0
    late_meta = {**booking.meta, "pick_up_at": (datetime.now(UTC) + timedelta(hours=10)).isoformat()}
    late = await provider(cancel).cancel("IE123456789", late_meta)
    assert late.refund_amount == 0 and late.penalty_amount == Decimal("150.00")


async def test_errors_and_configuration():
    with pytest.raises(SupplierUnavailable, match="not configured"):
        await provider(lambda r: httpx.Response(200), secrets={}).search(criteria())
    with pytest.raises(SupplierUnavailable, match="HTTP 502"):
        await provider(lambda r: httpx.Response(502)).search(criteria())
    with pytest.raises(SupplierRejected, match="No availability"):
        await provider(lambda r: httpx.Response(200, json={"OTA_VehAvailRateRS": {"Errors": {"Error": {
            "@ShortText": "No availability"}}}})).search(criteria())
    refused = provider(lambda r: httpx.Response(200, json={"OTA_VehResRS": {"VehResRSCore": {}}}))
    offer = (await provider(lambda r: httpx.Response(200, json=AVAIL_RS)).search(criteria()))[0]
    with pytest.raises(SupplierRejected, match="did not confirm"):
        await refused.book(offer.offer_ref, DRIVER, "g@example.com", client_reference="FZCAR002")

    info = ADAPTERS["cartrawler"]
    assert info.product == "car"
    settings, secrets = info.split({"base_url": URL, "client_id": "123456", "target": "Test", "currency": "EUR",
                                    "country": "IE", "language": "EN", "free_cancellation_hours": "24"})
    assert secrets == {"client_id": "123456"} and settings["free_cancellation_hours"] == 24
    assert isinstance(build_product_provider("cartrawler", "ct", FakeRedis(), settings, secrets),  # type: ignore[arg-type]
                      CarTrawlerProvider)
