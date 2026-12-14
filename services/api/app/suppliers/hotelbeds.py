"""Hotelbeds APItude Booking API (hotel-api 1.0) adapter - JSON over HTTPS (docs/AGENCY_CRM.md, part E).

Flow: POST /hotel-api/1.0/hotels (availability) -> POST /hotel-api/1.0/checkrates (price: current rate,
cancellation policies and rate comments) -> POST /hotel-api/1.0/bookings (book, our booking reference as
clientReference) -> GET /hotel-api/1.0/bookings/{reference} (status). Cancelling is
DELETE /hotel-api/1.0/bookings/{reference}?cancellationFlag=CANCELLATION. GET /hotel-api/1.0/status checks the
connection.

Every request is signed: header Api-key, and X-Signature = SHA-256 hex of api key + secret + Unix time in
seconds. Test keys from the Hotelbeds developer portal work against https://api.test.hotelbeds.com.

One offer is one rate of one room type (room choice): the hotel's rates are grouped on the storefront by the
`hotel_id` fact. Prices are Hotelbeds net rates in the account's contract currency. Hotelbeds asks that its
voucher wording ("Payable through ...") and the rate comments are shown to the guest: both are kept in the
booking's supplier meta and on the offer, and printed on the voucher.

Photos come from the Content API (GET /hotel-content-api/1.0/hotels?codes=...&fields=code,images), signed the
same way: one call per search for the hotels not yet known, kept in Redis for CONTENT_TTL (content changes
rarely, and test keys have a small daily allowance). The hotel's general view comes first, in Hotelbeds' own
order; images are served from photos.hotelbeds.com. If the Content API fails the search goes on without photos.

Rooms: the adults are shared evenly between the rooms and children go in the first room; uneven splits are
refused at search. Child ages come from the search (default CHILD_AGE).
"""

import base64
import hashlib
import json
import time as clock
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
import structlog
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

TEST_URL = "https://api.test.hotelbeds.com"
LIVE_URL = "https://api.hotelbeds.com"
API = "/hotel-api/1.0"
HTTP_TIMEOUT = 60.0
CHILD_AGE = 8
CHECK_IN, CHECK_OUT = time(15), time(11)   # shown as typical; the hotel's own times are in the rate comments
OFFER_TTL = timedelta(minutes=30)
RATES_PER_HOTEL = 6
CONTENT_API = "/hotel-content-api/1.0"
CONTENT_TIMEOUT = 8.0
CONTENT_TTL = timedelta(days=30)        # a hotel's photos
NO_CONTENT_TTL = timedelta(days=1)      # a hotel Hotelbeds has no photos for
CONTENT_PAUSE = timedelta(minutes=15)   # after a failed content call (quota, outage), before trying again
PHOTOS_PER_HOTEL = 6
PHOTO_URL = "https://photos.hotelbeds.com/giata/bigger/"   # 800 px wide

log = structlog.get_logger()


def _dec(value: object) -> Decimal:
    try:
        return Decimal(str(value)) if value not in (None, "") else Decimal(0)
    except InvalidOperation:
        return Decimal(0)


def _when(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _encode(spec: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(spec, sort_keys=True).encode()).decode().rstrip("=")


def _decode(ref: str) -> dict[str, Any]:
    try:
        spec = json.loads(base64.urlsafe_b64decode(ref + "=" * (-len(ref) % 4)))
    except (ValueError, json.JSONDecodeError) as exc:
        raise OfferNotFound("unknown offer") from exc
    if not isinstance(spec, dict) or not spec.get("k"):
        raise OfferNotFound("unknown offer")
    return spec


def _stars(category_code: str) -> int | None:
    digits = "".join(ch for ch in category_code if ch.isdigit())
    return int(digits[0]) if digits else None


def photos(images: list[dict[str, Any]]) -> list[str]:
    """A hotel's photo URLs, general views (GEN) first, each group in Hotelbeds' display order."""
    def order(img: dict[str, Any]) -> tuple[int, int, int]:
        return (0 if img.get("imageTypeCode") == "GEN" else 1, int(img.get("visualOrder") or 999),
                int(img.get("order") or 999))
    paths = [str(i["path"]).lstrip("/") for i in sorted(images, key=order) if i.get("path")]
    return [PHOTO_URL + path for path in dict.fromkeys(paths)][:PHOTOS_PER_HOTEL]


def penalty_now(policies: list[dict[str, Any]], now: datetime | None = None) -> Decimal:
    """Hotelbeds policies are cumulative: each `amount` applies from its `from` time. The highest one in force."""
    now = now or datetime.now(UTC)
    due = [_dec(p.get("amount")) for p in policies if p.get("from") and _when(str(p["from"])) <= now]
    return max(due, default=Decimal(0))


def occupancy(adults: int, children: int, rooms: int, ages: list[int]) -> list[dict[str, Any]]:
    """Hotelbeds occupancies count adults and children per room."""
    if rooms < 1 or adults < rooms or adults % rooms:
        raise SupplierRejected("Hotelbeds needs the same number of adults in each room")
    if children and rooms > 1:
        raise SupplierRejected("Hotelbeds searches with children are limited to one room here")
    occ: dict[str, Any] = {"rooms": rooms, "adults": adults // rooms, "children": children}
    if children:
        occ["paxes"] = [{"type": "CH", "age": a} for a in ages]
    return [occ]


class HotelbedsProvider:
    product: Product = "hotel"

    def __init__(self, code: str, settings: Mapping[str, Any], secrets: Mapping[str, Any],
                 transport: httpx.AsyncBaseTransport | None = None, redis: Redis | None = None) -> None:
        self.code = code
        self.base_url = str(settings.get("base_url") or TEST_URL).rstrip("/")
        self.max_hotels = int(settings.get("max_hotels") or 30)
        self.api_key = str(secrets.get("api_key") or "")
        self.secret = str(secrets.get("secret") or "")
        self._transport = transport
        self.redis = redis

    # ------------------------------------------------------------ transport
    def _headers(self) -> dict[str, str]:
        signature = hashlib.sha256(f"{self.api_key}{self.secret}{int(clock.time())}".encode()).hexdigest()
        return {"Api-key": self.api_key, "X-Signature": signature, "Accept": "application/json",
                "Accept-Encoding": "gzip", "Content-Type": "application/json"}

    async def _call(self, method: str, path: str, *, params: Mapping[str, Any] | None = None,
                    body: Mapping[str, Any] | None = None, gone: type[SupplierRejected] = SupplierRejected,
                    api: str = API, wait: float = HTTP_TIMEOUT) -> Any:
        if not self.api_key or not self.secret:
            raise SupplierUnavailable(f"{self.code}: the Hotelbeds API key and secret are not configured")
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=wait,
                                         transport=self._transport) as client:
                response = await client.request(method, api + path, params=params, headers=self._headers(),
                                                json=body)
        except httpx.HTTPError as exc:
            raise SupplierUnavailable(f"{self.code}: {type(exc).__name__}") from exc
        try:
            data = response.json() if response.content else {}
        except ValueError as exc:
            raise SupplierUnavailable(f"{self.code}: HTTP {response.status_code}, response is not JSON") from exc
        status = response.status_code
        if status < 400:
            return data
        error = data.get("error") if isinstance(data, dict) else None
        code = str((error or {}).get("code") or "") if isinstance(error, dict) else ""
        message = str((error or {}).get("message") or "") if isinstance(error, dict) else ""
        if status in (401, 403):
            raise SupplierUnavailable(f"{self.code}: Hotelbeds refused the API key or signature ({status})")
        if status == 429 or status >= 500:
            raise SupplierUnavailable(f"{self.code}: HTTP {status} {code}".rstrip())
        if status == 404:
            raise gone(message or "not found")
        raise gone(message or f"the supplier rejected the request ({code or status})")

    # ---------------------------------------------------------------- photos
    def _content_key(self, hotel_code: str) -> str:
        return f"hotelbeds:content:{self.base_url}:{hotel_code}"

    async def _photos(self, hotel_codes: list[str]) -> dict[str, list[str]]:
        """Photo URLs per hotel code: from Redis, the rest in one Content API call. Never fails the search."""
        codes = list(dict.fromkeys(c for c in hotel_codes if c))
        if not codes or self.redis is None:
            return {}
        cached = await self.redis.mget([self._content_key(c) for c in codes])
        found = {c: json.loads(v) for c, v in zip(codes, cached, strict=True) if v is not None}
        missing = [c for c in codes if c not in found]
        pause = f"hotelbeds:content:{self.base_url}:pause"
        if not missing or await self.redis.exists(pause):
            return found
        try:
            data = await self._call("GET", "/hotels", api=CONTENT_API, wait=CONTENT_TIMEOUT, params={
                "codes": ",".join(missing), "fields": "code,images", "language": "ENG", "from": 1,
                "to": len(missing), "useSecondaryLanguage": "false"})
        except (SupplierUnavailable, SupplierRejected) as exc:
            log.warning("hotelbeds.content_failed", provider=self.code, error=str(exc), hotels=len(missing))
            await self.redis.set(pause, "1", ex=int(CONTENT_PAUSE.total_seconds()))
            return found
        fetched = {str(h.get("code")): photos(h.get("images") or []) for h in data.get("hotels") or []}
        async with self.redis.pipeline(transaction=False) as pipe:
            for c in missing:
                urls = fetched.get(c, [])
                found[c] = urls
                pipe.set(self._content_key(c), json.dumps(urls),
                         ex=int((CONTENT_TTL if urls else NO_CONTENT_TTL).total_seconds()))
            await pipe.execute()
        return found

    @staticmethod
    def _with_photos(offer: ProductOffer, urls: list[str]) -> ProductOffer:
        return replace(offer, details={**offer.details, "image": urls[0], "images": urls}) if urls else offer

    # --------------------------------------------------------------- offers
    def _offer(self, hotel: Mapping[str, Any], room: Mapping[str, Any], rate: Mapping[str, Any],
               spec: dict[str, Any], currency: str) -> ProductOffer:
        start, end = date.fromisoformat(spec["s"]), date.fromisoformat(spec["e"])
        nights = max((end - start).days, 1)
        policies = [dict(p) for p in rate.get("cancellationPolicies") or []]
        total = _dec(rate.get("net"))
        taxes = rate.get("taxes") or {}
        tax_lines = taxes.get("taxes") or []
        included = sum((_dec(t.get("amount")) for t in tax_lines if t.get("included")), Decimal(0))
        at_hotel = [t for t in tax_lines if not t.get("included")]
        now = datetime.now(UTC)
        future = sorted(_when(str(p["from"])) for p in policies if p.get("from"))
        refundable = rate.get("rateClass") != "NRF" and bool(future) and future[0] > now
        if refundable:
            first = min(policies, key=lambda p: _when(str(p["from"])))
            policy = (f"Free cancellation until {_when(str(first['from'])):%d %b %Y %H:%M} UTC; after that "
                      f"{_dec(first.get('amount')):.2f} {currency} is charged")
        elif policies:
            policy = f"Non-refundable: {max(_dec(p.get('amount')) for p in policies):.2f} {currency} is charged"
        else:
            policy = "Non-refundable"
        board = str(rate.get("boardName") or "").capitalize()
        room_name = str(room.get("name") or "Room").capitalize()
        rooms = int(rate.get("rooms") or spec["r"])
        features = [f for f in (board, "Free cancellation" if refundable else "") if f]
        details: dict[str, Any] = {
            "hotel_id": f"hotelbeds:{hotel.get('code')}", "room": room_name, "board": board, "rooms": rooms,
            "nights": nights, "area": ", ".join(str(x) for x in (hotel.get("zoneName"), hotel.get("destinationName"))
                                                 if x),
        }
        if (stars := _stars(str(hotel.get("categoryCode") or ""))) is not None:
            details["stars"] = stars
        if at_hotel:
            details["pay_at_hotel"] = ", ".join(f"{_dec(t.get('amount')):.2f} {t.get('currency') or currency}"
                                                for t in at_hotel)
        if rate.get("rateComments"):
            details["rate_comments"] = str(rate["rateComments"])
        guests = {"adult": int(spec["a"]), **({"child": int(spec["c"])} if int(spec["c"]) else {})}
        category = " · ".join(x for x in (str(hotel.get("categoryName") or "").title(),
                                          f"{room_name}{f' x{rooms}' if rooms > 1 else ''}", board) if x)
        return ProductOffer(
            provider_code=self.code, offer_ref=_encode({**spec, "k": rate.get("rateKey")}), product="hotel",
            name=str(hotel.get("name") or "Hotel").title(), category=category,
            location=str(hotel.get("destinationCode") or spec["l"])[:3].upper(),
            location_name=str(hotel.get("destinationName") or spec["l"]).title(),
            start_at=datetime.combine(start, CHECK_IN, UTC), end_at=datetime.combine(end, CHECK_OUT, UTC),
            currency=currency, total_amount=total, taxes_amount=included, guests=guests, refundable=refundable,
            cancellation_policy=policy, expires_at=now + OFFER_TTL, features=features, details=details)

    async def search(self, criteria: ProductSearchCriteria) -> list[ProductOffer]:
        ages = list(criteria.child_ages) or [CHILD_AGE] * criteria.children
        body = {"stay": {"checkIn": criteria.start_date.isoformat(), "checkOut": criteria.end_date.isoformat()},
                "occupancies": occupancy(criteria.adults, criteria.children, criteria.rooms, ages),
                "destination": {"code": criteria.location}, "filter": {"maxHotels": self.max_hotels}}
        data = await self._call("POST", "/hotels", body=body)
        spec = {"l": criteria.location, "s": criteria.start_date.isoformat(), "e": criteria.end_date.isoformat(),
                "a": criteria.adults, "c": criteria.children, "r": criteria.rooms, "ages": ages}
        offers = []
        hotels = (data.get("hotels") or {}).get("hotels") or []
        pictures = await self._photos([str(h.get("code") or "") for h in hotels])
        for hotel in hotels:
            currency = str(hotel.get("currency") or "EUR")
            rates = [(room, rate) for room in hotel.get("rooms") or [] for rate in room.get("rates") or []
                     if rate.get("rateKey") and rate.get("net")]
            rates.sort(key=lambda rr: _dec(rr[1].get("net")))
            urls = pictures.get(str(hotel.get("code")), [])
            offers += [self._with_photos(self._offer(hotel, room, rate, spec, currency), urls)
                       for room, rate in rates[:RATES_PER_HOTEL]]
        return offers

    async def price(self, offer_ref: str) -> ProductOffer:
        spec = _decode(offer_ref)
        data = await self._call("POST", "/checkrates", body={"rooms": [{"rateKey": spec["k"]}]}, gone=OfferNotFound)
        hotel = data.get("hotel") or {}
        urls = (await self._photos([str(hotel.get("code") or "")])).get(str(hotel.get("code")), [])
        for room in hotel.get("rooms") or []:
            for rate in room.get("rates") or []:
                return self._with_photos(self._offer(hotel, room, rate, spec, str(hotel.get("currency") or "EUR")),
                                         urls)
        raise OfferNotFound("the room is no longer available")

    # ----------------------------------------------------------------- booking
    @staticmethod
    def _paxes(passengers: list[BookingPassenger], rooms: int, ages: list[int]) -> list[dict[str, Any]]:
        adults = [p for p in passengers if p.passenger_type == "adult"]
        children = [p for p in passengers if p.passenger_type != "adult"]
        per_room = max(len(adults) // max(rooms, 1), 1)
        out = [{"roomId": min(i // per_room + 1, rooms), "type": "AD", "name": p.given_name, "surname": p.family_name}
               for i, p in enumerate(adults)]
        out += [{"roomId": 1, "type": "CH", "age": ages[i] if i < len(ages) else CHILD_AGE, "name": p.given_name,
                 "surname": p.family_name} for i, p in enumerate(children)]
        return out

    async def book(self, offer_ref: str, passengers: list[BookingPassenger], contact_email: str,
                   client_reference: str, contact_phone: str | None = None) -> SupplierBooking:
        existing = await self.retrieve(client_reference)
        if existing is not None:
            return existing
        spec = _decode(offer_ref)
        lead = next((p for p in passengers if p.passenger_type == "adult"), passengers[0])
        body = {"holder": {"name": lead.given_name, "surname": lead.family_name},
                "rooms": [{"rateKey": spec["k"],
                           "paxes": self._paxes(passengers, int(spec["r"]), spec.get("ages", []))}],
                "clientReference": client_reference[:20], "remark": "", "tolerance": 2.00}
        data = await self._call("POST", "/bookings", body=body)
        return self._booking(data.get("booking") or {}, len(passengers))

    def _booking(self, b: Mapping[str, Any], guests: int) -> SupplierBooking:
        reference = str(b.get("reference") or "")
        if not reference:
            raise SupplierRejected("Hotelbeds did not confirm the booking")
        status = str(b.get("status") or "").upper()
        if status == "CANCELLED":
            return SupplierBooking(reference, "cancelled")
        supplier = b.get("hotel", {}).get("supplier") or b.get("supplier") or {}
        policies = [p for room in (b.get("hotel") or {}).get("rooms") or [] for rate in room.get("rates") or []
                    for p in rate.get("cancellationPolicies") or []]
        note = (f"Payable through {supplier.get('name')}, acting as agent for the service operating company, details "
                f"of which can be provided upon request. VAT: {supplier.get('vatNumber') or '-'} Reference: {reference}"
                if supplier.get("name") else None)
        meta = {"guests": guests, "currency": b.get("currency"), "total_net": str(b.get("totalNet") or ""),
                "cancellation_policies": policies, "voucher_note": note}
        return SupplierBooking(reference, "confirmed", meta={k: v for k, v in meta.items() if v not in (None, "")})

    async def retrieve(self, client_reference: str) -> SupplierBooking | None:
        today = datetime.now(UTC).date()
        data = await self._call("GET", "/bookings", params={
            "start": (today - timedelta(days=1)).isoformat(), "end": (today + timedelta(days=1)).isoformat(),
            "filterType": "CREATION", "from": 1, "to": 100})
        for b in (data.get("bookings") or {}).get("bookings") or []:
            if str(b.get("clientReference") or "").upper() == client_reference[:20].upper():
                full = await self._call("GET", f"/bookings/{b['reference']}")
                booking = full.get("booking") or b
                paxes = [p for room in (booking.get("hotel") or {}).get("rooms") or [] for p in room.get("paxes") or []]
                return self._booking(booking, len(paxes) or 1)
        return None

    async def ticket(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> SupplierBooking:
        """Hotelbeds bookings are final when confirmed; we issue one voucher number per guest."""
        data = await self._call("GET", f"/bookings/{supplier_reference}")
        status = str((data.get("booking") or {}).get("status") or "").upper()
        if status == "CANCELLED":
            raise SupplierRejected("the booking is cancelled at Hotelbeds")
        guests = int((meta or {}).get("guests") or 1)
        return SupplierBooking(supplier_reference, "ticketed",
                               [f"{supplier_reference}-{n}" for n in range(1, guests + 1)], dict(meta or {}))

    async def cancel(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> CancellationResult:
        meta = meta or {}
        data = await self._call("DELETE", f"/bookings/{supplier_reference}",
                                params={"cancellationFlag": "CANCELLATION"})
        b = data.get("booking") or {}
        currency = str(b.get("currency") or meta.get("currency") or "EUR")
        total = _dec(b.get("totalNet") or meta.get("total_net"))
        hotel = b.get("hotel") or {}
        if hotel.get("cancellationAmount") not in (None, ""):
            penalty = _dec(hotel.get("cancellationAmount"))
        else:
            penalty = penalty_now(list(meta.get("cancellation_policies") or []))
        penalty = min(penalty, total)
        return CancellationResult(cancelled=str(b.get("status") or "").upper() == "CANCELLED",
                                  refund_amount=total - penalty, penalty_amount=penalty, currency=currency)

    async def check(self) -> str:
        data = await self._call("GET", "/status")
        return f"Hotelbeds reachable ({data.get('status') or 'OK'}), {'test' if 'test' in self.base_url else 'live'}"
