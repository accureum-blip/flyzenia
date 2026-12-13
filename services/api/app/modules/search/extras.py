"""Seat and bag extras for a cached offer (suppliers that sell them).

The supplier's list is priced into the offer's selling currency at the current FX rate, with no markup, and cached
next to the offer, so a booking is charged exactly what the customer was shown. Booking validates the customer's
choice against that cache (resolve_extras)."""

import json
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.errors import Conflict, Unprocessable
from app.core.money import ZERO, round_money
from app.core.runtime import runtime
from app.modules.pricing.engine import fx_rate
from app.modules.pricing.service import load_fx
from app.modules.provider_routing.service import call_provider, provider_by_code
from app.modules.sales.context import SalesContext
from app.modules.search.offers import CachedOffer, load_offer
from app.modules.search.schemas import ExtraServiceOut, OfferExtrasOut, SeatMapOut
from app.suppliers.base import OfferExtras, SelectedService, SupplierError, supports_extras
from app.suppliers.registry import build_provider

UNAVAILABLE = "Seats and bags can't be added to this fare online."


def _key(offer_id: UUID) -> str:
    return f"offer_extras:{offer_id}"


@dataclass(frozen=True)
class ResolvedExtra:
    """A chosen extra, checked against the cached list and priced."""

    service_id: str
    kind: str
    passenger_sequence: int          # 1-based position in the booking's passenger list
    description: str
    journey_index: int | None
    segment_index: int | None
    seat: str | None
    quantity: int
    supplier_currency: str
    supplier_unit_amount: Decimal
    currency: str
    unit_amount: Decimal

    @property
    def amount(self) -> Decimal:
        return self.unit_amount * self.quantity

    def selected(self) -> SelectedService:
        return SelectedService(id=self.service_id, kind=self.kind, quantity=self.quantity,  # type: ignore[arg-type]
                               amount=self.supplier_unit_amount, currency=self.supplier_currency)


def _flight(offer: CachedOffer, journey: int, segment: int) -> str:
    try:
        s = offer.supplier.journeys[journey].segments[segment]
    except IndexError:
        return ""
    return f"{s.flight_number} {s.origin}-{s.destination}"


async def _priced(uow: UnitOfWork, offer: CachedOffer, raw: OfferExtras) -> dict[str, Any]:
    currency = offer.price.currency
    fx = await load_fx(uow, {s.currency for s in raw.services}, currency)
    services = []
    for s in raw.services:
        try:
            rate, _ = fx_rate(fx, s.currency, currency)
        except LookupError:
            continue      # no FX rate: cannot sell it
        services.append({
            "id": s.id, "kind": s.kind, "passenger_type": s.passenger_type, "passenger_number": s.passenger_number,
            "journey_index": s.journey_index, "segment_index": s.segment_index, "seat": s.seat,
            "description": s.description, "max_quantity": s.max_quantity,
            "amount": str(round_money(s.amount * rate, currency)),
            "supplier_amount": str(s.amount), "supplier_currency": s.currency,
        })
    seat_maps = [{"journey_index": m.journey_index, "segment_index": m.segment_index,
                  "flight": _flight(offer, m.journey_index, m.segment_index), "rows": m.rows}
                 for m in raw.seat_maps]
    return {"currency": currency, "services": services, "seat_maps": seat_maps}


def _out(offer: CachedOffer, data: dict[str, Any] | None, message: str | None = None) -> OfferExtrasOut:
    if not data or not data["services"]:
        return OfferExtrasOut(offer_id=offer.id, currency=offer.price.currency, available=False,
                              message=message or UNAVAILABLE, services=[], seat_maps=[])
    public = {k for k in ExtraServiceOut.model_fields}
    return OfferExtrasOut(
        offer_id=offer.id, currency=data["currency"], available=True,
        services=[ExtraServiceOut(**{k: v for k, v in s.items() if k in public}) for s in data["services"]],
        seat_maps=[SeatMapOut(**m) for m in data["seat_maps"]],
    )


async def offer_extras(uow: UnitOfWork, ctx: SalesContext, offer_id: UUID) -> OfferExtrasOut:
    rt = runtime()
    offer = await load_offer(rt.redis, offer_id, ctx)
    cached = await rt.redis.get(_key(offer_id))
    if cached is not None:
        return _out(offer, json.loads(cached))
    config = await provider_by_code(uow, offer.supplier.provider_code)
    if config is None:
        return _out(offer, None)
    provider = build_provider(config.adapter, config.code, rt.redis, config.settings, config.secrets)
    if not supports_extras(provider):
        return _out(offer, None)
    try:
        raw: OfferExtras = await call_provider(
            rt.db, rt.redis, config, "extras",
            lambda prov: prov.extras(offer.supplier.offer_ref))  # type: ignore[attr-defined]
    except SupplierError:
        return _out(offer, None, "Seats and bags can't be loaded right now. You can still book the flight.")
    data = await _priced(uow, offer, raw)
    await rt.redis.set(_key(offer_id), json.dumps(data), ex=rt.settings.offer_ttl_seconds)
    return _out(offer, data)


def resolve_extras(offer: CachedOffer, cached: dict[str, Any] | None, chosen: list[tuple[str, int]],
                   passenger_types: list[str]) -> list[ResolvedExtra]:
    """Check the customer's choice against the cached list. `chosen` is (service id, quantity) pairs and
    `passenger_types` the booking's passengers in order."""
    if not chosen:
        return []
    if cached is None:
        raise Conflict("Seat and bag prices have expired. Please review your extras again.",
                       extra={"code": "extras_expired"})
    by_id = {s["id"]: s for s in cached["services"]}
    ids = [i for i, _ in chosen]
    if len(ids) != len(set(ids)):
        raise Unprocessable("Each extra can be chosen once; use quantity for more bags")
    # "adult 2" -> booking passenger sequence
    sequence: dict[tuple[str, int], int] = {}
    seen: Counter[str] = Counter()
    for seq, kind in enumerate(passenger_types, start=1):
        seen[kind] += 1
        sequence[(kind, seen[kind])] = seq
    out: list[ResolvedExtra] = []
    for service_id, quantity in chosen:
        s = by_id.get(service_id)
        if s is None:
            raise Unprocessable("A selected seat or bag is no longer offered", extra={"service_id": service_id})
        if quantity > s["max_quantity"] or (s["kind"] == "seat" and quantity != 1):
            raise Unprocessable(f"Too many of '{s['description']}'", extra={"service_id": service_id})
        position = sequence.get((s["passenger_type"], s["passenger_number"]))
        if position is None:
            raise Unprocessable("A selected extra is for a passenger who is not on this booking")
        out.append(ResolvedExtra(
            service_id=service_id, kind=s["kind"], passenger_sequence=position, description=s["description"],
            journey_index=s["journey_index"], segment_index=s["segment_index"], seat=s["seat"], quantity=quantity,
            supplier_currency=s["supplier_currency"], supplier_unit_amount=Decimal(s["supplier_amount"]),
            currency=cached["currency"], unit_amount=Decimal(s["amount"])))
    seats = [(x.journey_index, x.segment_index, x.passenger_sequence) for x in out if x.kind == "seat"]
    if len(seats) != len(set(seats)):
        raise Unprocessable("Choose one seat per passenger on each flight")
    taken = [(x.journey_index, x.segment_index, x.seat) for x in out if x.kind == "seat"]
    if len(taken) != len(set(taken)):
        raise Unprocessable("Two passengers cannot have the same seat")
    if any(x.kind == "seat" and passenger_types[x.passenger_sequence - 1] == "infant" for x in out):
        raise Unprocessable("Infants travel on an adult's lap and cannot have a seat")
    return out


async def cached_extras(offer_id: UUID) -> dict[str, Any] | None:
    raw = await runtime().redis.get(_key(offer_id))
    return json.loads(raw) if raw is not None else None


def extras_total(extras: list[ResolvedExtra]) -> Decimal:
    return sum((x.amount for x in extras), ZERO)

