"""Deterministic mock flight provider for development and tests.

Offers are generated from a hash of the route and date, so the same search
always returns the same flights and prices. Supplier-side bookings are kept in
Redis so book/ticket/cancel are idempotent and survive API restarts.
Carriers are fictional.

Test hooks:
  * origin or destination "DRF": re-pricing returns a 7% higher fare
  * destination "ERR": search fails as unavailable (circuit-breaker testing)
  * passenger family name "Soldout": booking is rejected
  * passenger family name "Flaky": the first booking attempt fails transiently

Schedule changes: POST /v1/webhooks/suppliers/<code> with "X-Mock-Signature: t=<unix>,v1=<hex HMAC-SHA256 of
'<t>.' + body>" (key: the connection's webhook_secret, default MOCK_WEBHOOK_SECRET) and a body like
{"id": "evt_1", "type": "order.airline_initiated_change_detected",
 "data": {"object": {"order_ref": "<PNR>", "offer_ref": "<booking's offer ref>", "journey": 0, "shift_minutes": 95}}}
moves that journey by the given minutes once the change is accepted.

Extras: one checked bag (up to 2 per journey) for every passenger except infants, and a 30-row A320-style seat
map per flight; rows 1-5 cost more, rows 20+ are free, and some seats are taken.
"""

import base64
import hashlib
import hmac
import json
import secrets
import time as clock
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from redis.asyncio import Redis

from app.core.money import round_money
from app.suppliers.base import (
    BookingPassenger,
    CancellationResult,
    ExtraService,
    FareTerms,
    FlightSearchCriteria,
    Journey,
    OfferExtras,
    OfferNotFound,
    ScheduleChange,
    SeatMap,
    Segment,
    SelectedService,
    SupplierBooking,
    SupplierEvent,
    SupplierOffer,
    SupplierRejected,
    SupplierUnavailable,
    WebhookRejected,
)

CARRIERS = [("ZX", "Zenith Air"), ("QY", "Aurora Airways"), ("VK", "Meridian Air")]
BRANDS: dict[str, dict[str, Any]] = {
    "Saver": {"factor": Decimal("1.00"), "refundable": False, "cancel_penalty": None, "change_penalty": None,
              "checked_bags": 0},
    "Flex": {"factor": Decimal("1.35"), "refundable": True, "cancel_penalty": Decimal("50"),
             "change_penalty": Decimal("0"), "checked_bags": 1},
}
PAX_FACTOR = {"adult": Decimal("1"), "child": Decimal("0.75"), "infant": Decimal("0.10")}
TAX_RATE = Decimal("0.18")
CURRENCY = "USD"
KEY_PREFIX = "mocksup"
MOCK_WEBHOOK_SECRET = "mock-webhook-secret"  # noqa: S105 - development only
BAG_PRICE = Decimal("35.00")
SEAT_PRICES = ((5, Decimal("24.00")), (19, Decimal("9.00")))   # rows up to N cost this; later rows are free
SEAT_ROWS = 30
SEAT_LETTERS = ("A", "B", "C", None, "D", "E", "F")


def _h(*parts: object) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:12], 16)


def _whole_offer(per_passenger: Decimal | None, pax: dict[str, int]) -> Decimal | None:
    """Fare rules state penalties for the whole offer; the mock's are per passenger, as its cancellation charges."""
    return None if per_passenger is None else per_passenger * sum(pax.values())


def _encode(spec: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(spec, sort_keys=True).encode()).decode().rstrip("=")


def _decode(ref: str) -> dict:
    try:
        return json.loads(base64.urlsafe_b64decode(ref + "=" * (-len(ref) % 4)))
    except (ValueError, json.JSONDecodeError) as exc:
        raise OfferNotFound("unknown offer") from exc


class MockFlightProvider:
    def __init__(self, code: str, redis: Redis, secrets: Mapping[str, Any] | None = None) -> None:
        self.code = code
        self.redis = redis
        self.webhook_secret = str((secrets or {}).get("webhook_secret") or MOCK_WEBHOOK_SECRET)

    # ------------------------------------------------------------------ search
    async def search(self, criteria: FlightSearchCriteria) -> list[SupplierOffer]:
        if criteria.destination == "ERR":
            raise SupplierUnavailable("mock supplier unavailable for ERR")
        offers = []
        for flight_idx in range(3):
            for brand in BRANDS:
                spec = {
                    "o": criteria.origin, "d": criteria.destination,
                    "dd": criteria.departure_date.isoformat(),
                    "rd": criteria.return_date.isoformat() if criteria.return_date else None,
                    "a": criteria.adults, "c": criteria.children, "i": criteria.infants,
                    "cab": criteria.cabin, "f": flight_idx, "b": brand,
                }
                offers.append(self._build(spec, drift=False))
        return sorted(offers, key=lambda o: o.total_amount)

    async def price(self, offer_ref: str) -> SupplierOffer:
        spec = _decode(offer_ref)
        if date.fromisoformat(spec["dd"]) < datetime.now(UTC).date():
            raise OfferNotFound("departure date has passed")
        return self._build(spec, drift="DRF" in (spec["o"], spec["d"]))

    def _build(self, spec: dict, *, drift: bool) -> SupplierOffer:
        carrier, carrier_name = CARRIERS[(_h(spec["o"], spec["d"]) + spec["f"]) % len(CARRIERS)]
        journeys = [self._journey(spec["o"], spec["d"], date.fromisoformat(spec["dd"]), spec, carrier, carrier_name)]
        if spec["rd"]:
            journeys.append(
                self._journey(spec["d"], spec["o"], date.fromisoformat(spec["rd"]), spec, carrier, carrier_name))

        brand = BRANDS[spec["b"]]
        cabin_factor = {"economy": 1, "premium_economy": 1.6, "business": 3.2, "first": 5}[spec["cab"]]
        per_adult_fare = Decimal(120 + _h(spec["o"], spec["d"], spec["dd"]) % 680 + spec["f"] * 37)
        per_adult_fare *= Decimal(str(cabin_factor)) * brand["factor"] * len(journeys)
        if drift:
            per_adult_fare *= Decimal("1.07")
        pax = {"adult": spec["a"], "child": spec["c"], "infant": spec["i"]}
        fare = sum((per_adult_fare * PAX_FACTOR[t] * n for t, n in pax.items()), Decimal(0))
        fare = round_money(fare, CURRENCY)
        taxes = round_money(fare * TAX_RATE, CURRENCY)
        return SupplierOffer(
            provider_code=self.code,
            offer_ref=_encode(spec),
            journeys=journeys,
            currency=CURRENCY,
            total_amount=fare + taxes,
            taxes_amount=taxes,
            passengers={k: v for k, v in pax.items() if v},  # type: ignore[misc]
            fare=FareTerms(
                brand=spec["b"],
                refundable=brand["refundable"],
                change_penalty=_whole_offer(brand["change_penalty"], pax),
                cancel_penalty=_whole_offer(brand["cancel_penalty"], pax),
                checked_bags=brand["checked_bags"],
                cabin_bags=1,
            ),
            validating_carrier=carrier,
            expires_at=datetime.now(UTC) + timedelta(minutes=30),
        )

    def _journey(self, origin: str, destination: str, day: date, spec: dict, carrier: str, name: str) -> Journey:
        h = _h(origin, destination, day, spec["f"])
        departure = datetime.combine(day, time(hour=6 + (h + spec["f"] * 4) % 15, minute=(h % 4) * 15), UTC)
        duration = 75 + _h(min(origin, destination), max(origin, destination)) % 600
        arrival = departure + timedelta(minutes=duration)
        segment = Segment(
            carrier=carrier, carrier_name=name, flight_number=f"{carrier}{100 + h % 900}",
            origin=origin, destination=destination, departure_at=departure, arrival_at=arrival,
            cabin=spec["cab"], aircraft=["A320neo", "B737-8", "A321neo", "B787-9"][h % 4],
        )
        return Journey(origin=origin, destination=destination, departure_at=departure, arrival_at=arrival,
                       duration_minutes=duration, segments=[segment])

    async def check(self) -> str:
        return "Mock provider: always available"

    # ------------------------------------------------------------------ extras
    async def extras(self, offer_ref: str) -> OfferExtras:
        spec = _decode(offer_ref)
        offer = self._build(spec, drift=False)
        pax = [(t, n) for t in ("adult", "child") for n in range(1, int(spec["a" if t == "adult" else "c"]) + 1)]
        services: list[ExtraService] = []
        seat_maps: list[SeatMap] = []
        for j, journey in enumerate(offer.journeys):
            for kind, number in pax:
                services.append(ExtraService(
                    id=f"bag-{j}-{kind}-{number}", kind="bag", passenger_type=kind,  # type: ignore[arg-type]
                    passenger_number=number, amount=BAG_PRICE, currency=CURRENCY,
                    description="Checked bag up to 23 kg", max_quantity=2, journey_index=j))
            for k, seg in enumerate(journey.segments):
                rows = [[f"{r}{c}" if c else None for c in SEAT_LETTERS] for r in range(1, SEAT_ROWS + 1)]
                seat_maps.append(SeatMap(journey_index=j, segment_index=k, rows=rows))
                for row in rows:
                    for seat in row:
                        if seat is None or _h(seg.flight_number, seg.departure_at, seat) % 3 == 0:
                            continue           # aisle, or already taken
                        number_of_row = int(seat[:-1])
                        price = next((p for limit, p in SEAT_PRICES if number_of_row <= limit), Decimal(0))
                        for kind, number in pax:
                            services.append(ExtraService(
                                id=f"seat-{j}-{k}-{seat}-{kind}-{number}", kind="seat",
                                passenger_type=kind, passenger_number=number,  # type: ignore[arg-type]
                                amount=price, currency=CURRENCY, description=f"Seat {seat}",
                                journey_index=j, segment_index=k, seat=seat))
        return OfferExtras(services=services, seat_maps=seat_maps)

    # ----------------------------------------------------------------- booking
    def _key(self, client_reference: str) -> str:
        return f"{KEY_PREFIX}:{self.code}:booking:{client_reference}"

    async def book(self, offer_ref: str, passengers: list[BookingPassenger], contact_email: str,
                   client_reference: str, contact_phone: str | None = None,
                   services: list[SelectedService] | None = None) -> SupplierBooking:
        existing = await self.retrieve(client_reference)
        if existing:
            return existing                      # idempotent by our booking reference
        offer = await self.price(offer_ref)
        extras_total = sum((x.amount * x.quantity for x in services or []), Decimal(0))
        names = {p.family_name.lower() for p in passengers}
        if "soldout" in names:
            raise SupplierRejected("no seats available in the booked class")
        if "flaky" in names:
            attempts = await self.redis.incr(f"{KEY_PREFIX}:{self.code}:flaky:{client_reference}")
            if attempts == 1:
                raise SupplierUnavailable("mock transient failure")
        pnr = secrets.token_hex(3).upper()
        record = {
            "supplier_reference": pnr,
            "status": "confirmed",
            "ticket_numbers": [],
            "passenger_count": len(passengers),
            "currency": offer.currency,
            "total": str(offer.total_amount),
            "taxes": str(offer.taxes_amount),
            "brand": offer.fare.brand,
            "offer_ref": offer_ref,
            "services": [{"id": x.id, "quantity": x.quantity} for x in services or []],
            "extras_total": str(extras_total),
        }
        await self.redis.set(self._key(client_reference), json.dumps(record))
        await self.redis.set(f"{KEY_PREFIX}:{self.code}:pnr:{pnr}", client_reference)
        return SupplierBooking(supplier_reference=pnr, status="confirmed")

    # -------------------------------------------------------- schedule changes
    def parse_webhook(self, headers: Mapping[str, str], body: bytes) -> SupplierEvent:
        header = next((v for k, v in headers.items() if k.lower() == "x-mock-signature"), "")
        try:
            parts = dict(p.split("=", 1) for p in header.split(","))
            ts = int(parts["t"])
        except (KeyError, ValueError) as exc:
            raise WebhookRejected("missing signature") from exc
        expected = hmac.new(self.webhook_secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
        if abs(int(clock.time()) - ts) > 300 or not hmac.compare_digest(expected, parts.get("v1", "")):
            raise WebhookRejected("bad signature")
        try:
            event = json.loads(body)
            obj = event["data"]["object"]
            change_spec: dict[str, Any] = {"r": str(obj["order_ref"]), "o": str(obj["offer_ref"]),
                                           "j": int(obj.get("journey", 0)), "s": int(obj["shift_minutes"])}
            return SupplierEvent(id=str(event["id"]), type=str(event["type"]), order_ref=str(change_spec["r"]),
                                 change=self._change(change_spec, "pending"))
        except (ValueError, KeyError, TypeError) as exc:
            raise WebhookRejected("unreadable body") from exc

    def _change(self, spec: dict, status: str) -> ScheduleChange:
        journeys = self._build(_decode(spec["o"]), drift=False).journeys
        old = journeys[spec["j"]]
        return ScheduleChange(id="chg_" + _encode(spec), order_ref=spec["r"], removed=[old],
                              added=[_shift(old, spec["s"])], actions=["accept", "cancel"],
                              status=status)  # type: ignore[arg-type]

    async def schedule_changes(self, order_ref: str, meta: Mapping[str, Any] | None) -> list[ScheduleChange]:
        raw = await self.redis.get(f"{KEY_PREFIX}:{self.code}:changes:{order_ref}")
        return [self._change(c, "accepted") for c in json.loads(raw)] if raw else []

    async def accept_change(self, change_id: str) -> ScheduleChange:
        spec = _decode(change_id.removeprefix("chg_"))
        key = f"{KEY_PREFIX}:{self.code}:changes:{spec['r']}"
        accepted = json.loads(await self.redis.get(key) or "[]")
        if spec not in accepted:
            accepted.append(spec)
            await self.redis.set(key, json.dumps(accepted))
        return self._change(spec, "accepted")

    async def itinerary(self, order_ref: str, meta: Mapping[str, Any] | None) -> list[Journey]:
        _, record = await self._load_by_pnr(order_ref)
        if not record.get("offer_ref"):
            raise SupplierRejected("this mock booking predates itinerary tracking")
        journeys = list(self._build(_decode(record["offer_ref"]), drift=False).journeys)
        for c in await self.schedule_changes(order_ref, meta):
            spec = _decode(c.id.removeprefix("chg_"))
            journeys[spec["j"]] = _shift(journeys[spec["j"]], spec["s"])
        return journeys

    async def retrieve(self, client_reference: str) -> SupplierBooking | None:
        raw = await self.redis.get(self._key(client_reference))
        if raw is None:
            return None
        record = json.loads(raw)
        return SupplierBooking(record["supplier_reference"], record["status"], record["ticket_numbers"])

    async def _load_by_pnr(self, supplier_reference: str) -> tuple[str, dict]:
        client_reference = await self.redis.get(f"{KEY_PREFIX}:{self.code}:pnr:{supplier_reference}")
        if client_reference is None:
            raise SupplierRejected("unknown supplier reference")
        ref = str(client_reference)
        return ref, json.loads(str(await self.redis.get(self._key(ref))))

    async def ticket(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> SupplierBooking:
        client_reference, record = await self._load_by_pnr(supplier_reference)
        if record["status"] == "cancelled":
            raise SupplierRejected("booking is cancelled")
        if not record["ticket_numbers"]:
            count = record["passenger_count"]
            record["ticket_numbers"] = [f"999{secrets.randbelow(10**10):010d}" for _ in range(count)]
            record["status"] = "ticketed"
            await self.redis.set(self._key(client_reference), json.dumps(record))
        return SupplierBooking(supplier_reference, record["status"], record["ticket_numbers"])

    async def cancel(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> CancellationResult:
        client_reference, record = await self._load_by_pnr(supplier_reference)
        total, taxes = Decimal(record["total"]), Decimal(record["taxes"])
        if not record["ticket_numbers"]:
            # Void before ticketing: nothing was charged by the supplier, extras included.
            refund, penalty = total + Decimal(record.get("extras_total", "0")), Decimal(0)
        elif record["brand"] == "Flex":
            penalty = min(total, BRANDS["Flex"]["cancel_penalty"] * record["passenger_count"])
            refund = total - penalty
        else:
            refund, penalty = taxes, total - taxes
        if record["status"] != "cancelled":
            record["status"] = "cancelled"
            await self.redis.set(self._key(client_reference), json.dumps(record))
        return CancellationResult(cancelled=True, refund_amount=refund, penalty_amount=penalty,
                                  currency=record["currency"])


def _shift(journey: Journey, minutes: int) -> Journey:
    delta = timedelta(minutes=minutes)
    segments = [Segment(**{**seg.__dict__, "departure_at": seg.departure_at + delta,
                           "arrival_at": seg.arrival_at + delta}) for seg in journey.segments]
    return Journey(origin=journey.origin, destination=journey.destination, departure_at=journey.departure_at + delta,
                   arrival_at=journey.arrival_at + delta, duration_minutes=journey.duration_minutes, segments=segments)
