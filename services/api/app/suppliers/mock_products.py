"""Mock hotel, car and cruise suppliers: deterministic fictional inventory for development and tests.

Offers are rebuilt from their reference (the search criteria plus the option chosen), so prices are stable and
need no storage; bookings are kept in Redis. Test hooks, by location code: ERR = supplier unavailable,
DRF = price rises between search and booking. A guest named "Soldout" makes the booking fail.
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
    OfferNotFound,
    SupplierBooking,
    SupplierRejected,
    SupplierUnavailable,
)
from app.suppliers.products import Product, ProductOffer, ProductSearchCriteria

CURRENCY = "USD"
TAX_RATE = Decimal("0.12")
KEY_PREFIX = "mockprod"
CHILD_FACTOR = Decimal("0.5")
ONE_WAY_FEE = Decimal("45")
YOUNG_DRIVER_AGE, YOUNG_DRIVER_DAILY = 25, Decimal("12")
DEPOSIT_SHARE = Decimal("0.20")          # cruises sailing far enough ahead: 20% now, the rest 60 days before
BALANCE_DAYS = timedelta(days=60)

HOTELS = [("Harbour View Hotel", 4, Decimal("145")), ("The Linden", 3, Decimal("98")),
          ("Grand Meridian", 5, Decimal("260")), ("City Lights Inn", 2, Decimal("64"))]
ROOMS = [("Double room", "Room only", Decimal("1.00"), False), ("Double room", "Breakfast included",
                                                                Decimal("1.18"), True)]
CARS = [("Fiat 500 or similar", "Mini · Manual · 4 seats", Decimal("29")),
        ("VW Golf or similar", "Compact · Manual · 5 seats", Decimal("41")),
        ("Toyota RAV4 or similar", "SUV · Automatic · 5 seats", Decimal("68")),
        ("Mercedes E-Class or similar", "Premium · Automatic · 5 seats", Decimal("112"))]
CRUISES = [("Aurora Explorer", "Coastal highlights"), ("Meridian Star", "Island hopping")]
CABINS = [("Inside cabin", Decimal("85")), ("Ocean view cabin", Decimal("118")), ("Balcony cabin", Decimal("164"))]


def _encode(spec: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(spec, sort_keys=True).encode()).decode().rstrip("=")


def _decode(ref: str) -> dict[str, Any]:
    try:
        spec: dict[str, Any] = json.loads(base64.urlsafe_b64decode(ref + "=" * (-len(ref) % 4)))
        return spec
    except (ValueError, json.JSONDecodeError) as exc:
        raise OfferNotFound("unknown offer") from exc


def _h(*parts: object) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


class MockProductProvider:
    def __init__(self, code: str, product: Product, redis: Redis) -> None:
        self.code, self.product, self.redis = code, product, redis

    # ------------------------------------------------------------------ search
    def _options(self) -> list[tuple[int, int]]:
        if self.product == "hotel":
            return [(h, r) for h in range(len(HOTELS)) for r in range(len(ROOMS))]
        if self.product == "car":
            return [(c, 0) for c in range(len(CARS))] + [(c, 1) for c in range(len(CARS))]
        return [(s, c) for s in range(len(CRUISES)) for c in range(len(CABINS))]

    async def search(self, criteria: ProductSearchCriteria) -> list[ProductOffer]:
        if criteria.location == "ERR":
            raise SupplierUnavailable(f"mock {self.product} supplier unavailable for ERR")
        if criteria.end_date <= criteria.start_date:
            return []
        out = []
        for a, b in self._options():
            spec = {"l": criteria.location, "s": criteria.start_date.isoformat(), "e": criteria.end_date.isoformat(),
                    "a": criteria.adults, "c": criteria.children, "r": criteria.rooms, "x": a, "y": b}
            if self.product == "car":
                spec |= {"d": criteria.end_location, "t1": criteria.start_time.strftime("%H:%M"),
                         "t2": criteria.end_time.strftime("%H:%M"), "age": criteria.driver_age}
            out.append(self._offer(spec))
        return out

    async def price(self, offer_ref: str) -> ProductOffer:
        spec = _decode(offer_ref)
        offer = self._offer(spec)
        if spec["l"] == "DRF":       # price drift between search and booking
            bumped = round_money(offer.total_amount * Decimal("1.05"), CURRENCY)
            return ProductOffer(**{**offer.__dict__, "total_amount": bumped,
                                   "taxes_amount": round_money(bumped * TAX_RATE, CURRENCY)})
        return offer

    def _offer(self, spec: dict[str, Any]) -> ProductOffer:
        start, end = date.fromisoformat(spec["s"]), date.fromisoformat(spec["e"])
        days = max((end - start).days, 1)
        adults, children, rooms = int(spec["a"]), int(spec["c"]), max(int(spec.get("r", 1)), 1)
        a, b, loc = int(spec["x"]), int(spec["y"]), str(spec["l"])
        wiggle = Decimal(100 + _h(loc, a, b) % 15) / 100           # the same place always costs the same
        deposit: Decimal | None = None
        balance_due: date | None = None
        guests = {"adult": adults, **({"child": children} if children else {})}
        if self.product == "hotel":
            name, stars, nightly = HOTELS[a]
            room, board, factor, refundable = ROOMS[b]
            total = nightly * factor * wiggle * days * rooms
            category = f"{stars}-star · {room}{'s' if rooms > 1 else ''} x{rooms} · {board}"
            start_at = datetime.combine(start, time(15), UTC)
            end_at = datetime.combine(end, time(11), UTC)
            features = ["Free Wi-Fi", board] + (["Pool"] if stars >= 4 else [])
            details = {"hotel_id": f"mock:{loc}:{a}", "stars": stars, "room": room, "board": board, "rooms": rooms,
                       "nights": days,
                       "address": f"{10 + a} Harbour Street, {loc}", "check_in": "15:00", "check_out": "11:00"}
        elif self.product == "car":
            name, category, daily = CARS[a]
            refundable = b == 1
            drop = spec.get("d") or loc
            total = daily * wiggle * days * (Decimal("1.15") if refundable else Decimal(1))
            fees = []
            if drop != loc:
                total += ONE_WAY_FEE
                fees.append(f"One-way fee {ONE_WAY_FEE:.2f} {CURRENCY} included")
            if int(spec.get("age", 30)) < YOUNG_DRIVER_AGE:
                total += YOUNG_DRIVER_DAILY * days
                fees.append(f"Young driver fee {YOUNG_DRIVER_DAILY:.2f} {CURRENCY} a day included")
            start_at = datetime.combine(start, time.fromisoformat(spec.get("t1", "10:00")), UTC)
            end_at = datetime.combine(end, time.fromisoformat(spec.get("t2", "10:00")), UTC)
            features = ["Unlimited mileage", "Collision damage waiver"] + (["Free cancellation"] if refundable else [])
            details = {"days": days, "pick_up": f"{loc} airport, rental desk", "drop_off": f"{drop} airport",
                       "fuel": "Full to full", "deposit": "300.00 USD on a credit card"}
            if fees:
                details["fees"] = "; ".join(fees)
        else:
            ship, route = CRUISES[a]
            cabin, per_night = CABINS[b]
            refundable = b > 0
            total = per_night * wiggle * days * (adults + CHILD_FACTOR * children)
            name = f"{ship}: {route}"
            category = cabin
            start_at = datetime.combine(start, time(17), UTC)
            end_at = datetime.combine(end, time(8), UTC)
            features = ["Full board", "Port taxes included"]
            details = {"ship": ship, "cabin": cabin, "nights": days, "embark": f"Port of {loc}, 15:00",
                       "disembark": f"Port of {loc}, 08:00"}
            if start - BALANCE_DAYS > date.today() + timedelta(days=7):   # far enough ahead to pay in two parts
                balance_due = start - BALANCE_DAYS
        total = round_money(total, CURRENCY)
        policy = ("Free cancellation until 48 hours before; after that the first night or day is charged"
                  if refundable else "Non-refundable: nothing is returned if you cancel")
        if balance_due is not None:
            deposit = round_money(total * DEPOSIT_SHARE, CURRENCY)
            policy = (f"The deposit is non-refundable; the balance is due by {balance_due:%d %b %Y}. "
                      "Cancelling before then forfeits the deposit")
        return ProductOffer(
            provider_code=self.code, offer_ref=_encode(spec), product=self.product, name=name, category=category,
            location=loc, location_name=f"{loc} (mock)",
            end_location=spec.get("d") if self.product == "car" and spec.get("d") not in (None, loc) else None,
            start_at=start_at, end_at=end_at, currency=CURRENCY,
            total_amount=total, taxes_amount=round_money(total * TAX_RATE, CURRENCY), guests=guests,
            refundable=refundable, cancellation_policy=policy, features=features, details=details,
            expires_at=datetime.now(UTC) + timedelta(minutes=30), deposit_amount=deposit, balance_due=balance_due)

    # ----------------------------------------------------------------- booking
    def _key(self, client_reference: str) -> str:
        return f"{KEY_PREFIX}:{self.code}:booking:{client_reference}"

    async def book(self, offer_ref: str, passengers: list[BookingPassenger], contact_email: str,
                   client_reference: str, contact_phone: str | None = None) -> SupplierBooking:
        existing = await self.retrieve(client_reference)
        if existing:
            return existing                      # idempotent by our booking reference
        offer = await self.price(offer_ref)
        if "soldout" in {p.family_name.lower() for p in passengers}:
            raise SupplierRejected(f"no availability for this {self.product}")
        ref = self.product[0].upper() + secrets.token_hex(3).upper()
        record = {"supplier_reference": ref, "status": "confirmed", "ticket_numbers": [],
                  "guest_count": len(passengers), "currency": offer.currency, "total": str(offer.total_amount),
                  "refundable": offer.refundable,
                  "deposit": str(offer.deposit_amount) if offer.deposit_amount is not None else None}
        await self.redis.set(self._key(client_reference), json.dumps(record))
        await self.redis.set(f"{KEY_PREFIX}:{self.code}:ref:{ref}", client_reference)
        return SupplierBooking(supplier_reference=ref, status="confirmed")

    async def retrieve(self, client_reference: str) -> SupplierBooking | None:
        raw = await self.redis.get(self._key(client_reference))
        if raw is None:
            return None
        r = json.loads(raw)
        return SupplierBooking(r["supplier_reference"], r["status"], r["ticket_numbers"])

    async def _load(self, supplier_reference: str) -> tuple[str, dict[str, Any]]:
        client_reference = await self.redis.get(f"{KEY_PREFIX}:{self.code}:ref:{supplier_reference}")
        if client_reference is None:
            raise SupplierRejected("unknown supplier reference")
        ref = str(client_reference)
        return ref, json.loads(str(await self.redis.get(self._key(ref))))

    async def ticket(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> SupplierBooking:
        client_reference, r = await self._load(supplier_reference)
        if r["status"] == "cancelled":
            raise SupplierRejected("booking is cancelled")
        if not r["ticket_numbers"]:
            r["ticket_numbers"] = [f"{supplier_reference}-{n}" for n in range(1, r["guest_count"] + 1)]
            r["status"] = "ticketed"
            await self.redis.set(self._key(client_reference), json.dumps(r))
        return SupplierBooking(supplier_reference, r["status"], r["ticket_numbers"])

    async def cancel(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> CancellationResult:
        client_reference, r = await self._load(supplier_reference)
        total = Decimal(r["total"])
        if r.get("deposit") and not r["ticket_numbers"]:
            # Cruise lines keep the deposit once the booking is made: it is the cancellation penalty.
            refund = total - Decimal(r["deposit"])
        else:
            refund = total if (not r["ticket_numbers"] or r["refundable"]) else Decimal(0)
        if r["status"] != "cancelled":
            r["status"] = "cancelled"
            await self.redis.set(self._key(client_reference), json.dumps(r))
        return CancellationResult(cancelled=True, refund_amount=refund, penalty_amount=total - refund,
                                  currency=r["currency"])

    async def check(self) -> str:
        return f"Mock {self.product} supplier ready (no credentials needed)"
