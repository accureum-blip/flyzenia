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
"""

import base64
import hashlib
import json
import secrets
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from redis.asyncio import Redis

from app.core.money import round_money
from app.suppliers.base import (
    BookingPassenger,
    CancellationResult,
    FareTerms,
    FlightSearchCriteria,
    Journey,
    OfferNotFound,
    Segment,
    SupplierBooking,
    SupplierOffer,
    SupplierRejected,
    SupplierUnavailable,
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


def _h(*parts: object) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:12], 16)


def _encode(spec: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(spec, sort_keys=True).encode()).decode().rstrip("=")


def _decode(ref: str) -> dict:
    try:
        return json.loads(base64.urlsafe_b64decode(ref + "=" * (-len(ref) % 4)))
    except (ValueError, json.JSONDecodeError) as exc:
        raise OfferNotFound("unknown offer") from exc


class MockFlightProvider:
    def __init__(self, code: str, redis: Redis) -> None:
        self.code = code
        self.redis = redis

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
                change_penalty=brand["change_penalty"],
                cancel_penalty=brand["cancel_penalty"],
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

    # ----------------------------------------------------------------- booking
    def _key(self, client_reference: str) -> str:
        return f"{KEY_PREFIX}:{self.code}:booking:{client_reference}"

    async def book(self, offer_ref: str, passengers: list[BookingPassenger], contact_email: str,
                   client_reference: str, contact_phone: str | None = None) -> SupplierBooking:
        existing = await self.retrieve(client_reference)
        if existing:
            return existing                      # idempotent by our booking reference
        offer = await self.price(offer_ref)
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
        }
        await self.redis.set(self._key(client_reference), json.dumps(record))
        await self.redis.set(f"{KEY_PREFIX}:{self.code}:pnr:{pnr}", client_reference)
        return SupplierBooking(supplier_reference=pnr, status="confirmed")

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
            refund, penalty = total, Decimal(0)  # void before ticketing: nothing was charged by the supplier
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
