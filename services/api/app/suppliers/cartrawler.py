"""CarTrawler car rental adapter - OpenTravel (OTA) car messages in CarTrawler's JSON form (docs/AGENCY_CRM.md,
part F).

Messages: OTA_VehAvailRateRQ (search, with a different drop-off place for one-way rentals), OTA_VehRateRuleRQ
(price: re-check a car by its reference), OTA_VehResRQ (book), OTA_VehCancelRQ (cancel). Every request carries the
POS block with the client id CarTrawler issues at onboarding (RequestorID Type 16, ID_Context CARTRAWLER), the
target (Test or Production), currency, language and the customer's country of residence.

Each message is POSTed to the configured endpoint as `{"<message name>": {...}}` with `?type=<message name>`;
attributes use CarTrawler's "@Name" keys. Answers are read defensively (wrapped or bare, single objects or
lists). The exact endpoint and any account-specific fields (for example how prepaid bookings are paid) come from
CarTrawler's onboarding pack and must be checked against their test environment before going live.

Cancellation: CarTrawler's standard terms allow free cancellation until a number of hours before pick-up
(setting free_cancellation_hours, default 48); after that nothing is refunded unless CarTrawler's cancel answer
gives an amount.

Bookings are remembered in Redis by our booking reference, so a retried booking job does not book twice.
"""

import base64
import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from redis.asyncio import Redis

from app.suppliers.base import (
    BookingPassenger,
    CancellationResult,
    OfferNotFound,
    SupplierBooking,
    SupplierRejected,
    SupplierUnavailable,
)
from app.suppliers.products import Product, ProductOffer, ProductSearchCriteria

HTTP_TIMEOUT = 60.0
OFFER_TTL = timedelta(minutes=20)
VERSION = "1.005"
TRANSMISSION = {"Automatic": "Automatic", "Manual": "Manual"}


# ---------------------------------------------------------------- JSON helpers
def _a(obj: Any, name: str, default: Any = None) -> Any:
    """An OTA attribute, written "@Name" by CarTrawler (or plain "Name")."""
    if not isinstance(obj, Mapping):
        return default
    value = obj.get(f"@{name}", obj.get(name))
    return default if value is None else value


def _list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _children(container: Any, inner: str) -> list[Any]:
    """OTA wraps repeated elements (VehVendorAvails > VehVendorAvail); JSON forms may or may not keep the wrapper."""
    if isinstance(container, Mapping) and inner in container:
        return _list(container[inner])
    return _list(container)


def _dec(value: Any) -> Decimal:
    try:
        return Decimal(str(value)) if value not in (None, "") else Decimal(0)
    except InvalidOperation:
        return Decimal(0)


def _find(obj: Any, key: str) -> Any:
    """First value under `key` anywhere in the answer (rate rules put TotalCharge in different places)."""
    if isinstance(obj, Mapping):
        if key in obj:
            return obj[key]
        for v in obj.values():
            found = _find(v, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find(v, key)
            if found is not None:
                return found
    return None


def _encode(spec: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(spec, sort_keys=True).encode()).decode().rstrip("=")


def _decode(ref: str) -> dict[str, Any]:
    try:
        spec = json.loads(base64.urlsafe_b64decode(ref + "=" * (-len(ref) % 4)))
    except (ValueError, json.JSONDecodeError) as exc:
        raise OfferNotFound("unknown offer") from exc
    if not isinstance(spec, dict) or not spec.get("ref"):
        raise OfferNotFound("unknown offer")
    return spec


def _ota_time(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%S")


class CarTrawlerProvider:
    product: Product = "car"

    def __init__(self, code: str, settings: Mapping[str, Any], secrets: Mapping[str, Any], redis: Redis | None,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.code = code
        self.base_url = str(settings.get("base_url") or "")
        self.target = str(settings.get("target") or "Test")
        self.currency = str(settings.get("currency") or "EUR")
        self.country = str(settings.get("country") or "GB").upper()
        self.language = str(settings.get("language") or "EN")
        self.free_hours = int(settings.get("free_cancellation_hours") or 48)
        self.max_offers = int(settings.get("max_offers") or 40)
        self.client_id = str(secrets.get("client_id") or "")
        self.redis = redis
        self._transport = transport

    # ------------------------------------------------------------ transport
    def _pos(self) -> dict[str, Any]:
        return {"Source": [{"@ISOCurrency": self.currency, "RequestorID": {
            "@Type": "16", "@ID": self.client_id, "@ID_Context": "CARTRAWLER"}}]}

    def _envelope(self, body: Mapping[str, Any]) -> dict[str, Any]:
        return {"@xmlns": "http://www.opentravel.org/OTA/2003/05", "@Version": VERSION, "@Target": self.target,
                "@PrimaryLangID": self.language, "POS": self._pos(), **body}

    async def _call(self, message: str, body: Mapping[str, Any], *,
                    gone: type[SupplierRejected] = SupplierRejected) -> dict[str, Any]:
        if not self.base_url or not self.client_id:
            raise SupplierUnavailable(f"{self.code}: the CarTrawler endpoint and client id are not configured")
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, transport=self._transport) as client:
                response = await client.post(self.base_url, params={"type": message},
                                             json={message: self._envelope(body)},
                                             headers={"Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise SupplierUnavailable(f"{self.code}: {type(exc).__name__}") from exc
        if response.status_code in (401, 403):
            raise SupplierUnavailable(f"{self.code}: CarTrawler refused the client id ({response.status_code})")
        if response.status_code == 429 or response.status_code >= 500:
            raise SupplierUnavailable(f"{self.code}: HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise SupplierUnavailable(f"{self.code}: HTTP {response.status_code}, response is not JSON") from exc
        answer = message[:-2] + "RS"
        rs = data.get(answer, data) if isinstance(data, Mapping) else {}
        errors = _children(rs.get("Errors"), "Error") if isinstance(rs, Mapping) else []
        if errors:
            first = errors[0]
            text = str(_a(first, "ShortText") or (first.get("#text") if isinstance(first, Mapping) else first) or
                       "the supplier refused the request")
            raise gone(text)
        if response.status_code >= 400:
            raise gone(f"the supplier refused the request (HTTP {response.status_code})")
        return dict(rs)

    # --------------------------------------------------------------- search
    @staticmethod
    def _times(c: ProductSearchCriteria) -> tuple[datetime, datetime]:
        return (datetime.combine(c.start_date, c.start_time, UTC), datetime.combine(c.end_date, c.end_time, UTC))

    def _rental_core(self, start: datetime, end: datetime, pick: str, drop: str) -> dict[str, Any]:
        return {"@PickUpDateTime": _ota_time(start), "@ReturnDateTime": _ota_time(end),
                "PickUpLocation": {"@CodeContext": "IATA", "@LocationCode": pick},
                "ReturnLocation": {"@CodeContext": "IATA", "@LocationCode": drop}}

    def _offer(self, spec: dict[str, Any], total: Decimal, currency: str) -> ProductOffer:
        start, end = datetime.fromisoformat(spec["s"]), datetime.fromisoformat(spec["e"])
        free_until = start - timedelta(hours=self.free_hours)
        refundable = free_until > datetime.now(UTC)
        policy = (f"Free cancellation until {free_until:%d %b %Y %H:%M} (local time at pick-up); after that the "
                  "rental is not refunded" if refundable else "Not refundable: pick-up is too close to cancel free")
        days = max((end - start + timedelta(hours=23)).days, 1)
        details: dict[str, Any] = {k: v for k, v in {
            "days": days, "supplier": spec.get("vendor"), "pick_up": spec.get("pick_desk") or f"{spec['l']}",
            "drop_off": spec.get("drop_desk") or spec.get("d") or spec["l"], "fuel": spec.get("fuel"),
            "seats": spec.get("seats"), "bags": spec.get("bags"), "transmission": spec.get("gear"),
            "car_code": spec.get("acriss"), "image": spec.get("img"),
        }.items() if v not in (None, "")}
        features = [f for f in (spec.get("gear"), "Air conditioning" if spec.get("ac") else None,
                                "Unlimited mileage" if spec.get("unl") else None,
                                "Free cancellation" if refundable else None) if f]
        category = " · ".join(str(x) for x in (spec.get("vendor"), spec.get("gear"),
                                               f"{spec['seats']} seats" if spec.get("seats") else None) if x)
        drop = spec.get("d")
        return ProductOffer(
            provider_code=self.code, offer_ref=_encode(spec), product="car", name=str(spec.get("name") or "Car"),
            category=category or "Car", location=spec["l"], location_name=str(spec.get("pick_name") or spec["l"]),
            end_location=drop if drop and drop != spec["l"] else None, start_at=start, end_at=end,
            currency=currency, total_amount=total, taxes_amount=Decimal(0), guests={"adult": int(spec.get("a", 1))},
            refundable=refundable, cancellation_policy=policy, expires_at=datetime.now(UTC) + OFFER_TTL,
            features=features, details=details)

    async def search(self, criteria: ProductSearchCriteria) -> list[ProductOffer]:
        start, end = self._times(criteria)
        rs = await self._call("OTA_VehAvailRateRQ", {
            "VehAvailRQCore": {"@Status": "Available",
                               "VehRentalCore": self._rental_core(start, end, criteria.location, criteria.drop_off),
                               "DriverType": {"@Age": criteria.driver_age}},
            "VehAvailRQInfo": {"Customer": {"Primary": {"CitizenCountryName": {"@Code": self.country}}}}})
        core = rs.get("VehAvailRSCore") or {}
        offers: list[ProductOffer] = []
        for vendor_avail in _children(core.get("VehVendorAvails"), "VehVendorAvail"):
            vendor = vendor_avail.get("Vendor") or {}
            vendor_name = _a(vendor, "CompanyShortName") or _a(vendor, "Code") or ""
            location = _find(vendor_avail.get("Info"), "LocationDetails")
            pick_desk = _a(_list(location)[0] if location else None, "Name")
            for avail in _children(vendor_avail.get("VehAvails"), "VehAvail"):
                c = avail.get("VehAvailCore") or {}
                if str(_a(c, "Status", "Available")) != "Available":
                    continue
                vehicle = c.get("Vehicle") or {}
                charge = _list(c.get("TotalCharge"))[0] if c.get("TotalCharge") else {}
                ref = _find(c.get("TPA_Extensions"), "RefID") or {}
                total = _dec(_a(charge, "EstimatedTotalAmount") or _a(charge, "RateTotalAmount"))
                if not _a(ref, "ID") or total <= 0:
                    continue
                rate = _list(c.get("RentalRate"))[0] if c.get("RentalRate") else {}
                fuel = _find(c.get("TPA_Extensions"), "FuelPolicy")
                spec = {
                    "ref": _a(ref, "ID"), "dt": _a(ref, "DateTime"), "l": criteria.location, "d": criteria.end_location,
                    "s": start.isoformat(), "e": end.isoformat(), "age": criteria.driver_age,
                    "a": criteria.adults + criteria.children, "t": str(total),
                    "c": str(_a(charge, "CurrencyCode") or self.currency),
                    "name": _a(vehicle.get("VehMakeModel"), "Name"), "acriss": _a(vehicle.get("VehMakeModel"), "Code"),
                    "vendor": vendor_name, "gear": TRANSMISSION.get(str(_a(vehicle, "TransmissionType")), None),
                    "ac": str(_a(vehicle, "AirConditionInd", "")).lower() == "true",
                    "seats": _a(vehicle, "PassengerQuantity"), "bags": _a(vehicle, "BaggageQuantity"),
                    "unl": str(_a(rate.get("RateDistance") if isinstance(rate, Mapping) else None, "Unlimited", ""))
                    .lower() == "true",
                    "fuel": _a(fuel, "Type"), "pick_desk": pick_desk, "img": vehicle.get("PictureURL"),
                }
                offers.append(self._offer(spec, total, spec["c"]))
        offers.sort(key=lambda o: o.total_amount)
        return offers[: self.max_offers]

    async def price(self, offer_ref: str) -> ProductOffer:
        spec = _decode(offer_ref)
        rs = await self._call("OTA_VehRateRuleRQ", {"Reference": {
            "@Type": "16", "@ID": spec["ref"], "@ID_Context": "CARTRAWLER", "@DateTime": spec.get("dt")}},
            gone=OfferNotFound)
        charge = _list(_find(rs, "TotalCharge"))
        total = _dec(_a(charge[0], "EstimatedTotalAmount") or _a(charge[0], "RateTotalAmount")) if charge else None
        currency = str(_a(charge[0], "CurrencyCode") or spec["c"]) if charge else spec["c"]
        if total is None or total <= 0:
            total = _dec(spec["t"])
        return self._offer({**spec, "t": str(total), "c": currency}, total, currency)

    # ----------------------------------------------------------------- booking
    def _key(self, client_reference: str) -> str:
        return f"cartrawler:{self.code}:res:{client_reference}"

    async def book(self, offer_ref: str, passengers: list[BookingPassenger], contact_email: str,
                   client_reference: str, contact_phone: str | None = None) -> SupplierBooking:
        existing = await self.retrieve(client_reference)
        if existing is not None:
            return existing
        spec = _decode(offer_ref)
        driver = next((p for p in passengers if p.passenger_type == "adult"), passengers[0])
        primary: dict[str, Any] = {"PersonName": {"GivenName": driver.given_name, "Surname": driver.family_name},
                                   "Email": contact_email, "CitizenCountryName": {"@Code": self.country}}
        if contact_phone:
            primary["Telephone"] = {"@PhoneTechType": "1", "@PhoneNumber": contact_phone}
        start, end = datetime.fromisoformat(spec["s"]), datetime.fromisoformat(spec["e"])
        rs = await self._call("OTA_VehResRQ", {
            "VehResRQCore": {"@Status": "All", "VehRentalCore": self._rental_core(start, end, spec["l"],
                                                                                  spec.get("d") or spec["l"]),
                             "Customer": {"Primary": primary}, "DriverType": {"@Age": spec.get("age", 30)}},
            "VehResRQInfo": {"Reference": {"@Type": "16", "@ID": spec["ref"], "@ID_Context": "CARTRAWLER",
                                           "@DateTime": spec.get("dt")},
                             "TPA_Extensions": {"ClientReference": client_reference}}}, gone=SupplierRejected)
        conf = _list(_find(rs, "ConfID"))
        confirmation = next((_a(c, "ID") for c in conf if str(_a(c, "Type")) == "14"), None) or (
            _a(conf[0], "ID") if conf else None)
        if not confirmation:
            raise SupplierRejected("CarTrawler did not confirm the booking")
        meta = {"surname": driver.family_name, "guests": len(passengers), "total": spec["t"], "currency": spec["c"],
                "pick_up_at": spec["s"], "free_cancellation_hours": self.free_hours}
        booking = SupplierBooking(str(confirmation), "confirmed", meta=meta)
        if self.redis is not None:
            await self.redis.set(self._key(client_reference),
                                 json.dumps({"ref": booking.supplier_reference, "meta": meta}), ex=86400 * 400)
        return booking

    async def retrieve(self, client_reference: str) -> SupplierBooking | None:
        if self.redis is None:
            return None
        raw = await self.redis.get(self._key(client_reference))
        if raw is None:
            return None
        saved = json.loads(raw)
        return SupplierBooking(saved["ref"], "confirmed", meta=saved["meta"])

    async def ticket(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> SupplierBooking:
        """A confirmed CarTrawler reservation is the rental voucher; one number per traveller."""
        guests = int((meta or {}).get("guests") or 1)
        return SupplierBooking(supplier_reference, "ticketed",
                               [f"{supplier_reference}-{n}" for n in range(1, guests + 1)], dict(meta or {}))

    async def cancel(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> CancellationResult:
        meta = meta or {}
        rs = await self._call("OTA_VehCancelRQ", {"VehCancelRQCore": {
            "@CancelType": "Book",
            "UniqueID": {"@Type": "15", "@ID": supplier_reference, "@ID_Context": "CARTRAWLER"},
            "PersonName": {"Surname": meta.get("surname") or ""}}})
        status = str(_a(rs.get("VehCancelRSCore"), "CancelStatus") or _a(rs, "CancelStatus") or "")
        total = _dec(meta.get("total"))
        penalty_node = _find(rs, "CancelPenalty") or _find(rs, "AmountPercent")
        if penalty_node is not None and _a(_list(penalty_node)[0], "Amount") is not None:
            penalty = _dec(_a(_list(penalty_node)[0], "Amount"))
        else:
            pick_up = datetime.fromisoformat(str(meta.get("pick_up_at"))) if meta.get("pick_up_at") else None
            hours = int(meta.get("free_cancellation_hours") or self.free_hours)
            free = pick_up is not None and datetime.now(UTC) < pick_up - timedelta(hours=hours)
            penalty = Decimal(0) if free else total
        penalty = min(penalty, total)
        return CancellationResult(cancelled=status.lower() == "cancelled", refund_amount=total - penalty,
                                  penalty_amount=penalty, currency=str(meta.get("currency") or self.currency))

    async def check(self) -> str:
        start = datetime.now(UTC).date() + timedelta(days=30)
        offers = await self.search(ProductSearchCriteria(product="car", location="LHR", start_date=start,
                                                         end_date=start + timedelta(days=3)))
        return f"CarTrawler ({self.target}) answered: {len(offers)} cars at LHR in 30 days"
