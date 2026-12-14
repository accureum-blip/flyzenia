"""Duffel flights API (v2) adapter - JSON over HTTPS.

Extras: bags come from the offer's available services (GET /air/offers/{id}?return_available_services=true), seats
from GET /air/seat_maps?offer_id=. Duffel sells them only with an instant order, so a booking with extras is paid
from the balance when it is booked.

Flow: POST /air/offer_requests (search) -> GET /air/offers/{id} (price) -> POST /air/orders (book: a "hold" order
when the offer allows it, otherwise an "instant" order paid from the Duffel balance) -> POST /air/payments (ticket a
hold order) -> GET /air/orders/{id} (status and ticket numbers). Cancelling is a two-step quote and confirm:
POST /air/order_cancellations, then POST /air/order_cancellations/{id}/actions/confirm.

Connection settings (non-secret): base_url, order_type, max_connections, max_offers, supplier_timeout.
Secret: access_token (test tokens start "duffel_test_"; the sandbox airline is Duffel Airways, ZZ).

Airline schedule changes: Duffel posts webhooks (signed "X-Duffel-Signature: t=<unix>,v1=<hex HMAC-SHA256 of
'<t>.' + raw body>" with the webhook's secret) for order.airline_initiated_change_detected and order events.
GET /air/airline_initiated_changes?order_id= lists an order's changes; POST .../{id}/actions/accept accepts one.

Our booking reference is stored in the order's metadata, so a booking whose answer was lost can be found again.

Times are the airports' local wall-clock times, carried as UTC-tagged datetimes like the rest of the platform's
supplier data; journey durations come from Duffel's own slice duration, never computed across time zones.
"""

import base64
import hashlib
import hmac
import json
import re
import time
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.suppliers.base import (
    BookingPassenger,
    Cabin,
    CancellationResult,
    ExtraService,
    FareTerms,
    FlightSearchCriteria,
    Journey,
    OfferExtras,
    OfferNotFound,
    PassengerType,
    ScheduleChange,
    SeatMap,
    Segment,
    SelectedService,
    SupplierBooking,
    SupplierEvent,
    SupplierOffer,
    SupplierPending,
    SupplierRejected,
    SupplierUnavailable,
    WebhookRejected,
)

LIVE_URL = "https://api.duffel.com"
API_VERSION = "v2"
TEST_TOKEN_PREFIX = "duffel_test_"  # noqa: S105 - a prefix, not a credential
CABINS: set[str] = {"economy", "premium_economy", "business", "first"}
CHILD_AGE = 8          # Duffel prices non-adults by age; the search form only knows the passenger type
INFANT_AGE = 1
GONE_CODES = {"offer_no_longer_available", "offer_request_already_booked", "not_found", "already_booked"}
HTTP_TIMEOUT = 60.0
WEBHOOK_TOLERANCE_S = 300
DURATION_RE = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:\d+S)?)?$")


# --------------------------------------------------------------------- helpers
def _dec(value: object, default: Decimal = Decimal(0)) -> Decimal:
    try:
        return Decimal(str(value)) if value not in (None, "") else default
    except InvalidOperation:
        return default


def _dt(value: str | None) -> datetime:
    """'2030-06-07T23:10:00' (local, no offset) -> UTC-tagged wall-clock time."""
    if not value:
        raise SupplierRejected("the supplier returned a flight without a time")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SupplierRejected(f"unexpected date from supplier: {value!r}") from exc
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _minutes(duration: str | None) -> int | None:
    m = DURATION_RE.match(duration or "")
    if not m or not any(m.groups()):
        return None
    days, hours, minutes = (int(g or 0) for g in m.groups())
    return days * 1440 + hours * 60 + minutes


def _code(obj: Mapping[str, Any] | None, key: str = "iata_code") -> str:
    return str((obj or {}).get(key) or "")


def _passenger_type(p: Mapping[str, Any]) -> PassengerType:
    kind = str(p.get("type") or "")
    if kind == "adult":
        return "adult"
    if kind.startswith("infant"):
        return "infant"
    if kind == "child":
        return "child"
    age = p.get("age")
    if age is None:
        return "adult"
    return "infant" if int(age) < 2 else "child" if int(age) < 18 else "adult"


def _encode_ref(spec: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(spec, sort_keys=True).encode()).decode().rstrip("=")


def _decode_ref(ref: str) -> dict[str, Any]:
    try:
        spec = json.loads(base64.urlsafe_b64decode(ref + "=" * (-len(ref) % 4)))
    except (ValueError, json.JSONDecodeError) as exc:
        raise OfferNotFound("unknown offer") from exc
    if not isinstance(spec, dict) or not str(spec.get("o", "")).startswith("off_"):
        raise OfferNotFound("unknown offer")
    return spec


def _error_text(body: Any) -> tuple[str, str]:
    """First Duffel error as (code, user-facing message)."""
    errors = body.get("errors") if isinstance(body, dict) else None
    if not errors or not isinstance(errors, list):
        return "", ""
    first = errors[0] if isinstance(errors[0], dict) else {}
    return str(first.get("code") or ""), str(first.get("message") or first.get("title") or "")


# --------------------------------------------------------------------- adapter
class DuffelProvider:
    def __init__(self, code: str, settings: Mapping[str, Any], secrets: Mapping[str, Any],
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.code = code
        self.base_url = str(settings.get("base_url") or LIVE_URL).rstrip("/")
        self.order_type = str(settings.get("order_type") or "hold")
        max_connections = settings.get("max_connections")
        self.max_connections = None if max_connections in (None, "") else int(max_connections)
        self.max_offers = int(settings.get("max_offers") or 60)
        self.supplier_timeout = int(settings.get("supplier_timeout") or 20)
        self.token = str(secrets.get("access_token") or "")
        self._secrets = secrets
        self._transport = transport

    @property
    def test_mode(self) -> bool:
        return self.token.startswith(TEST_TOKEN_PREFIX)

    # ------------------------------------------------------------ transport
    async def _call(self, method: str, path: str, *, params: Mapping[str, Any] | None = None,
                    data: Mapping[str, Any] | None = None, not_found: type[SupplierRejected] = SupplierRejected,
                    ) -> Any:
        """One API call; returns the response's `data`. Raises the platform's supplier errors."""
        if not self.token:
            raise SupplierUnavailable(f"{self.code}: the Duffel access token is not configured")
        headers = {"Authorization": f"Bearer {self.token}", "Duffel-Version": API_VERSION,
                   "Accept": "application/json", "Accept-Encoding": "gzip"}
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=HTTP_TIMEOUT,
                                         transport=self._transport) as client:
                response = await client.request(method, path, params=params, headers=headers,
                                                json={"data": data} if data is not None else None)
        except httpx.HTTPError as exc:
            raise SupplierUnavailable(f"{self.code}: {type(exc).__name__}") from exc
        try:
            body = response.json() if response.content else {}
        except ValueError as exc:
            raise SupplierUnavailable(f"{self.code}: HTTP {response.status_code}, response is not JSON") from exc
        status = response.status_code
        if status < 400:
            return body.get("data") if isinstance(body, dict) else None
        code, message = _error_text(body)
        if status in (401, 403):
            raise SupplierUnavailable(f"{self.code}: Duffel refused the access token ({code or status})")
        if status == 429 or status >= 500:
            raise SupplierUnavailable(f"{self.code}: HTTP {status} {code}".rstrip())
        if status == 404 or code in GONE_CODES:
            raise not_found(message or "the offer is no longer available")
        raise SupplierRejected(message or f"the supplier rejected the request ({code or status})")

    # --------------------------------------------------------------- search
    def _search_body(self, c: FlightSearchCriteria) -> dict[str, Any]:
        slices = [{"origin": c.origin, "destination": c.destination, "departure_date": c.departure_date.isoformat()}]
        if c.return_date:
            slices.append({"origin": c.destination, "destination": c.origin,
                           "departure_date": c.return_date.isoformat()})
        passengers: list[dict[str, Any]] = [{"type": "adult"} for _ in range(c.adults)]
        passengers += [{"age": CHILD_AGE} for _ in range(c.children)]
        passengers += [{"age": INFANT_AGE} for _ in range(c.infants)]
        body: dict[str, Any] = {"slices": slices, "passengers": passengers, "cabin_class": c.cabin}
        if self.max_connections is not None:
            body["max_connections"] = self.max_connections
        return body

    async def search(self, criteria: FlightSearchCriteria) -> list[SupplierOffer]:
        data = await self._call("POST", "/air/offer_requests",
                                params={"return_offers": "true", "supplier_timeout": self.supplier_timeout * 1000},
                                data=self._search_body(criteria))
        offers = []
        for raw in (data or {}).get("offers") or []:
            try:
                offers.append(self._offer(raw, criteria.cabin))
            except (SupplierRejected, KeyError, TypeError, ValueError):
                continue   # skip one malformed offer rather than the whole result
        offers.sort(key=lambda o: o.total_amount)
        return offers[: self.max_offers]

    def _offer(self, raw: Mapping[str, Any], cabin: Cabin) -> SupplierOffer:
        currency = str(raw["total_currency"])
        total = _dec(raw["total_amount"])
        pax: dict[PassengerType, int] = {"adult": 0, "child": 0, "infant": 0}
        for p in raw.get("passengers") or []:
            pax[_passenger_type(p)] += 1
        journeys, bags, cabin_bags, brands, found_cabin = self._journeys(raw.get("slices") or [], cabin)
        conditions = raw.get("conditions") or {}
        refund = conditions.get("refund_before_departure") or {}
        change = conditions.get("change_before_departure") or {}
        # Offer-level conditions cover every passenger. Missing conditions, an allowed change without an amount, or a
        # penalty in another currency than the offer's are shown as "ask us" rather than guessed.
        known = bool(refund) and bool(change) and all(
            c.get("penalty_amount") is not None and (c.get("penalty_currency") or currency) == currency
            for c in (refund, change) if c.get("allowed"))
        fare = FareTerms(
            brand=" + ".join(dict.fromkeys(b for b in brands if b)) or "Standard",
            refundable=bool(refund.get("allowed")),
            change_penalty=_dec(change.get("penalty_amount")) if change.get("allowed") else None,
            cancel_penalty=_dec(refund.get("penalty_amount")) if refund.get("allowed") else None,
            checked_bags=bags, cabin_bags=cabin_bags, conditions_known=known,
        )
        expires = raw.get("expires_at")
        spec = {"o": raw["id"], "p": str(total), "c": currency, "cab": found_cabin,
                "pax": {k: v for k, v in pax.items()}}
        return SupplierOffer(
            provider_code=self.code, offer_ref=_encode_ref(spec), journeys=journeys, currency=currency,
            total_amount=total, taxes_amount=_dec(raw.get("tax_amount")), passengers=pax, fare=fare,
            validating_carrier=_code(raw.get("owner")) or self._first_carrier(journeys),
            expires_at=_dt(expires) if expires else datetime.now(UTC) + timedelta(minutes=20),
        )

    @staticmethod
    def _first_carrier(journeys: list[Journey]) -> str:
        return journeys[0].segments[0].carrier if journeys else ""

    def _journeys(self, slices: list[Mapping[str, Any]], cabin: Cabin,
                  ) -> tuple[list[Journey], int, int, list[str], Cabin]:
        journeys: list[Journey] = []
        checked: list[int] = []
        carry_on: list[int] = []
        brands: list[str] = []
        found: Cabin = cabin
        for s in slices:
            segments = []
            for seg in s.get("segments") or []:
                marketing = seg.get("marketing_carrier") or seg.get("operating_carrier") or {}
                seg_pax = seg.get("passengers") or []
                seg_cabin = str((seg_pax[0] if seg_pax else {}).get("cabin_class") or cabin)
                if seg_cabin in CABINS:
                    found = seg_cabin  # type: ignore[assignment]
                for p in seg_pax[:1]:
                    by_type: dict[str, int] = {}
                    for bag in p.get("baggages") or []:
                        by_type[str(bag.get("type"))] = by_type.get(str(bag.get("type")), 0) + int(
                            bag.get("quantity") or 0)
                    checked.append(by_type.get("checked", 0))
                    carry_on.append(by_type.get("carry_on", 0))
                segments.append(Segment(
                    carrier=_code(marketing), carrier_name=str(marketing.get("name") or _code(marketing)),
                    flight_number=f"{_code(marketing)}{seg.get('marketing_carrier_flight_number') or ''}",
                    origin=_code(seg.get("origin")), destination=_code(seg.get("destination")),
                    departure_at=_dt(seg.get("departing_at")), arrival_at=_dt(seg.get("arriving_at")),
                    cabin=found, aircraft=str((seg.get("aircraft") or {}).get("name") or "") or None,
                ))
            if not segments:
                raise SupplierRejected("the supplier returned a journey without flights")
            duration = _minutes(s.get("duration"))
            if duration is None:   # fall back to wall clock - only exact within one time zone
                duration = int((segments[-1].arrival_at - segments[0].departure_at).total_seconds() // 60)
            brands.append(str(s.get("fare_brand_name") or ""))
            journeys.append(Journey(
                origin=_code(s.get("origin")) or segments[0].origin,
                destination=_code(s.get("destination")) or segments[-1].destination,
                departure_at=segments[0].departure_at, arrival_at=segments[-1].arrival_at,
                duration_minutes=duration, segments=segments,
            ))
        return journeys, min(checked) if checked else 0, min(carry_on) if carry_on else 0, brands, found

    # ---------------------------------------------------------------- price
    async def _get_offer(self, offer_id: str, services: bool = False) -> Mapping[str, Any]:
        data = await self._call("GET", f"/air/offers/{offer_id}",
                                params={"return_available_services": "true" if services else "false"},
                                not_found=OfferNotFound)
        if not data:
            raise OfferNotFound("the offer is no longer available")
        return data  # type: ignore[no-any-return]

    async def price(self, offer_ref: str) -> SupplierOffer:
        spec = _decode_ref(offer_ref)
        raw = await self._get_offer(spec["o"])
        return self._offer(raw, spec.get("cab") or "economy")

    # --------------------------------------------------------------- extras
    @staticmethod
    def _passenger_keys(raw_offer: Mapping[str, Any]) -> dict[str, tuple[PassengerType, int]]:
        """Duffel passenger id -> (type, 1-based position within that type), in the offer's order."""
        seen: dict[PassengerType, int] = {"adult": 0, "child": 0, "infant": 0}
        keys: dict[str, tuple[PassengerType, int]] = {}
        for p in raw_offer.get("passengers") or []:
            kind = _passenger_type(p)
            seen[kind] += 1
            keys[str(p["id"])] = (kind, seen[kind])
        return keys

    @staticmethod
    def _segment_keys(raw_offer: Mapping[str, Any]) -> dict[str, tuple[int, int]]:
        """Duffel segment id -> (journey index, segment index)."""
        return {str(seg.get("id")): (j, k) for j, s in enumerate(raw_offer.get("slices") or [])
                for k, seg in enumerate(s.get("segments") or [])}

    @staticmethod
    def _bag_description(service: Mapping[str, Any]) -> str:
        meta = service.get("metadata") or {}
        label = "Cabin bag" if meta.get("type") == "carry_on" else "Checked bag"
        weight = meta.get("maximum_weight_kg")
        return f"{label} up to {weight} kg" if weight else label

    def _bags(self, raw: Mapping[str, Any]) -> list[ExtraService]:
        pax, segs = self._passenger_keys(raw), self._segment_keys(raw)
        out = []
        for svc in raw.get("available_services") or []:
            if svc.get("type") != "baggage":
                continue
            journeys = sorted({segs[str(x)][0] for x in svc.get("segment_ids") or [] if str(x) in segs})
            for pid in svc.get("passenger_ids") or []:
                if str(pid) not in pax:
                    continue
                kind, number = pax[str(pid)]
                out.append(ExtraService(
                    id=str(svc["id"]), kind="bag", passenger_type=kind, passenger_number=number,
                    amount=_dec(svc.get("total_amount")), currency=str(svc.get("total_currency")),
                    description=self._bag_description(svc), max_quantity=max(int(svc.get("maximum_quantity") or 1), 1),
                    journey_index=journeys[0] if len(journeys) == 1 else None,
                ))
        return out

    def _seats(self, raw: Mapping[str, Any], maps: list[Mapping[str, Any]]) -> tuple[list[ExtraService], list[SeatMap]]:
        pax, segs = self._passenger_keys(raw), self._segment_keys(raw)
        services: list[ExtraService] = []
        seat_maps: list[SeatMap] = []
        for m in maps:
            where = segs.get(str(m.get("segment_id")))
            if where is None:
                continue
            journey, segment = where
            rows: list[list[str | None]] = []
            for cabin in m.get("cabins") or []:
                for row in cabin.get("rows") or []:
                    cells: list[str | None] = []
                    for i, section in enumerate(row.get("sections") or []):
                        if i:
                            cells.append(None)          # aisle between sections
                        for el in section.get("elements") or []:
                            if el.get("type") != "seat" or not el.get("designator"):
                                cells.append(None)
                                continue
                            seat = str(el["designator"])
                            cells.append(seat)
                            for svc in el.get("available_services") or []:
                                if str(svc.get("passenger_id")) not in pax:
                                    continue
                                kind, number = pax[str(svc["passenger_id"])]
                                services.append(ExtraService(
                                    id=str(svc["id"]), kind="seat", passenger_type=kind, passenger_number=number,
                                    amount=_dec(svc.get("total_amount")), currency=str(svc.get("total_currency")),
                                    description=f"Seat {seat}", journey_index=journey, segment_index=segment,
                                    seat=seat))
                    if any(c is not None for c in cells):
                        rows.append(cells)
            if rows:
                seat_maps.append(SeatMap(journey_index=journey, segment_index=segment, rows=rows))
        return services, seat_maps

    async def extras(self, offer_ref: str) -> OfferExtras:
        """Bags and seats on sale for this offer. A missing seat map (many airlines) just means no seats."""
        spec = _decode_ref(offer_ref)
        raw = await self._get_offer(spec["o"], services=True)
        try:
            maps = await self._call("GET", "/air/seat_maps", params={"offer_id": spec["o"]})
        except SupplierRejected:
            maps = []
        seats, seat_maps = self._seats(raw, list(maps or []))
        return OfferExtras(services=self._bags(raw) + seats, seat_maps=seat_maps)

    @staticmethod
    def _check_services(raw: Mapping[str, Any], services: list[SelectedService]) -> None:
        """Bags must still be on sale at no more than the agreed price. Seats are checked by Duffel at booking."""
        on_sale = {str(s["id"]): s for s in raw.get("available_services") or []}
        for chosen in services:
            if chosen.kind != "bag":
                continue
            current = on_sale.get(chosen.id)
            if current is None:
                raise SupplierRejected("a selected bag is no longer available")
            if chosen.quantity > int(current.get("maximum_quantity") or 1):
                raise SupplierRejected("too many bags selected for this passenger")
            price = _dec(current.get("total_amount"))
            if price > chosen.amount + Decimal("0.01"):
                raise SupplierRejected(f"the bag price increased from {chosen.amount} to {price} "
                                       f"{current.get('total_currency')} while booking")

    # ----------------------------------------------------------------- book
    @staticmethod
    def _passengers(raw_offer: Mapping[str, Any], passengers: list[BookingPassenger], email: str, phone: str,
                    ) -> list[dict[str, Any]]:
        """Match our passengers to the offer's passenger ids by type, in order; infants ride on adults' laps."""
        ids: dict[PassengerType, list[str]] = {"adult": [], "child": [], "infant": []}
        for p in raw_offer.get("passengers") or []:
            ids[_passenger_type(p)].append(str(p["id"]))
        out: list[dict[str, Any]] = []
        used: dict[PassengerType, int] = {"adult": 0, "child": 0, "infant": 0}
        for p in passengers:
            if p.gender not in ("male", "female"):
                raise SupplierRejected("passenger gender (male/female) is required by this supplier")
            if p.date_of_birth is None:
                raise SupplierRejected("passenger date of birth is required by this supplier")
            pool = ids[p.passenger_type]
            if used[p.passenger_type] >= len(pool):
                raise SupplierRejected("the passengers do not match the offer; search again")
            entry: dict[str, Any] = {
                "id": pool[used[p.passenger_type]], "title": "mr" if p.gender == "male" else "ms",
                "given_name": p.given_name, "family_name": p.family_name,
                "born_on": p.date_of_birth.isoformat(), "gender": "m" if p.gender == "male" else "f",
                "email": email, "phone_number": phone,
            }
            used[p.passenger_type] += 1
            if p.document_number:
                doc: dict[str, Any] = {"type": "passport", "unique_identifier": p.document_number}
                if p.nationality:
                    doc["issuing_country_code"] = p.nationality.upper()
                if p.document_expiry:
                    doc["expires_on"] = p.document_expiry.isoformat()
                entry["identity_documents"] = [doc]
            out.append(entry)
        if any(used[k] != len(v) for k, v in ids.items()):
            raise SupplierRejected("the passengers do not match the offer; search again")
        adults = [e for e, p in zip(out, passengers, strict=True) if p.passenger_type == "adult"]
        infants = [e for e, p in zip(out, passengers, strict=True) if p.passenger_type == "infant"]
        if len(infants) > len(adults):
            raise SupplierRejected("each infant must travel with an adult")
        for adult, infant in zip(adults, infants, strict=False):
            adult["infant_passenger_id"] = infant["id"]
        return out

    async def book(self, offer_ref: str, passengers: list[BookingPassenger], contact_email: str,
                   client_reference: str, contact_phone: str | None = None,
                   services: list[SelectedService] | None = None) -> SupplierBooking:
        existing = await self.retrieve(client_reference)
        if existing is not None and existing.status != "cancelled":
            return existing                         # idempotent by our booking reference
        if not contact_phone:
            raise SupplierRejected("a contact phone number (international format, e.g. +447700900123) is required")
        spec = _decode_ref(offer_ref)
        services = services or []
        raw = await self._get_offer(spec["o"], services=bool(services))
        currency = str(raw.get("total_currency") or spec["c"])
        total = _dec(raw.get("total_amount"))
        expected = _dec(spec.get("p"))
        if expected and total > expected + Decimal("0.01"):
            # Nothing is held yet: refuse so the customer sees the new fare before anything is booked.
            raise SupplierRejected(f"the fare increased from {expected} to {total} {currency} while booking")
        self._check_services(raw, services)
        if any(s.currency != currency for s in services):
            raise SupplierRejected("extras must be priced in the fare's currency")
        requirements = raw.get("payment_requirements") or {}
        # Duffel sells seats and bags only with an instant order.
        instant = (self.order_type == "instant" or bool(requirements.get("requires_instant_payment"))
                   or bool(services))
        body: dict[str, Any] = {
            "type": "instant" if instant else "hold", "selected_offers": [spec["o"]],
            "passengers": self._passengers(raw, passengers, contact_email, contact_phone),
            "metadata": {"client_reference": client_reference[:50]},
        }
        if services:
            body["services"] = [{"id": s.id, "quantity": s.quantity} for s in services]
        if instant:
            amount = total + sum((s.amount * s.quantity for s in services), Decimal(0))
            body["payments"] = [{"type": "balance", "currency": currency, "amount": f"{amount:.2f}"}]
        # If the answer is lost (timeout), the order may still exist: the job retries and retrieve() finds it.
        order = await self._call("POST", "/air/orders", data=body)
        return self._from_order(order)

    def _from_order(self, order: Mapping[str, Any]) -> SupplierBooking:
        payment = order.get("payment_status") or {}
        tickets = [str(d.get("unique_identifier")) for d in order.get("documents") or []
                   if d.get("type") == "electronic_ticket" and d.get("unique_identifier")]
        if order.get("cancelled_at") or order.get("cancellation"):
            state = "cancelled"
        elif tickets:
            state = "ticketed"
        else:
            state = "confirmed"
        meta = {"order_id": order.get("id"), "booking_reference": order.get("booking_reference"),
                "price": str(order.get("total_amount") or ""), "currency": order.get("total_currency"),
                "order_type": order.get("type"), "awaiting_payment": bool(payment.get("awaiting_payment")),
                "payment_required_by": payment.get("payment_required_by"),
                "price_guarantee_expires_at": payment.get("price_guarantee_expires_at"),
                "live_mode": order.get("live_mode")}
        return SupplierBooking(supplier_reference=str(order.get("booking_reference") or order.get("id")),
                               status=state, ticket_numbers=tickets, meta=meta)  # type: ignore[arg-type]

    # ------------------------------------------------------------- retrieve
    async def retrieve(self, client_reference: str) -> SupplierBooking | None:
        """Find the order carrying our reference among the latest page of orders (bookings are retried within
        minutes of a lost answer, so the order is recent)."""
        orders = await self._call("GET", "/air/orders", params={"limit": 50})
        for order in orders or []:
            if (order.get("metadata") or {}).get("client_reference") == client_reference[:50]:
                return self._from_order(order)
        return None

    async def _order(self, meta: Mapping[str, Any] | None) -> SupplierBooking:
        order_id = (meta or {}).get("order_id")
        if not order_id:
            raise SupplierRejected("the booking has no Duffel order id; it cannot be managed automatically")
        return self._from_order(await self._call("GET", f"/air/orders/{order_id}"))

    # --------------------------------------------------------------- ticket
    async def ticket(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> SupplierBooking:
        current = await self._order(meta)
        if current.status == "ticketed":
            return current
        if current.status == "cancelled":
            raise SupplierRejected(f"order {current.meta['order_id']} is cancelled at the supplier")
        if current.meta["awaiting_payment"]:
            deadline = current.meta.get("payment_required_by")
            if deadline and _dt(deadline) < datetime.now(UTC):
                raise SupplierRejected(f"the hold expired at {deadline} UTC; the seats were released")
            # Pay the current price: Duffel rejects a payment that does not match the order total.
            await self._call("POST", "/air/payments", data={
                "order_id": current.meta["order_id"],
                "payment": {"type": "balance", "currency": current.meta["currency"],
                            "amount": current.meta["price"]}})
            current = await self._order(meta)
        if current.status != "ticketed":
            raise SupplierPending(f"{self.code}: ticketing of order {current.meta['order_id']} is in progress")
        return current

    # --------------------------------------------------------------- cancel
    async def cancel(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> CancellationResult:
        current = await self._order(meta)
        price = _dec(current.meta.get("price"))
        currency = str(current.meta.get("currency") or "")
        if current.status == "cancelled":
            return CancellationResult(cancelled=True, refund_amount=price, penalty_amount=Decimal(0),
                                      currency=currency)
        quote = await self._call("POST", "/air/order_cancellations", data={"order_id": current.meta["order_id"]})
        confirmed = await self._call("POST", f"/air/order_cancellations/{quote['id']}/actions/confirm")
        result = confirmed or quote
        if current.meta["awaiting_payment"]:
            # An unpaid hold costs nothing to release.
            return CancellationResult(cancelled=True, refund_amount=Decimal(0), penalty_amount=Decimal(0),
                                      currency=currency)
        refund = _dec(result.get("refund_amount"))
        return CancellationResult(cancelled=True, refund_amount=refund, penalty_amount=max(price - refund, Decimal(0)),
                                  currency=str(result.get("refund_currency") or currency))

    # ------------------------------------------------------- schedule changes
    def parse_webhook(self, headers: Mapping[str, str], body: bytes) -> SupplierEvent:
        secret = str(self._secrets.get("webhook_secret") or "")
        if not secret:
            raise WebhookRejected(f"{self.code}: no webhook secret is configured")
        header = next((v for k, v in headers.items() if k.lower() == "x-duffel-signature"), "")
        try:
            parts = dict(p.strip().split("=", 1) for p in header.split(","))
            ts = int(parts["t"])
        except (KeyError, ValueError) as exc:
            raise WebhookRejected("missing or malformed X-Duffel-Signature") from exc
        if abs(int(time.time()) - ts) > WEBHOOK_TOLERANCE_S:
            raise WebhookRejected("stale webhook timestamp")
        expected = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, parts.get("v1", "")):
            raise WebhookRejected("bad webhook signature")
        try:
            event = json.loads(body)
            event_id, event_type = str(event["id"]), str(event["type"])
            obj = (event.get("data") or {}).get("object") or {}
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise WebhookRejected("unreadable webhook body") from exc
        if not isinstance(obj, dict):
            obj = {}
        change = None
        order_ref = None
        if "order_id" in obj and ("added" in obj or "removed" in obj):
            try:
                change = self._change(obj)
            except (SupplierRejected, KeyError, TypeError, ValueError):
                change = None
            order_ref = str(obj["order_id"])
        elif str(obj.get("id", "")).startswith("ord_"):
            order_ref = str(obj["id"])
        elif obj.get("order_id"):
            order_ref = str(obj["order_id"])
        return SupplierEvent(id=event_id, type=event_type, order_ref=order_ref, change=change)

    def _change(self, raw: Mapping[str, Any]) -> ScheduleChange:
        removed = self._journeys(raw.get("removed") or [], "economy")[0] if raw.get("removed") else []
        added = self._journeys(raw.get("added") or [], "economy")[0] if raw.get("added") else []
        taken = str(raw.get("action_taken") or "")
        status = {"accepted": "accepted", "cancelled": "cancelled", "changed": "changed"}.get(taken, "pending")
        return ScheduleChange(id=str(raw["id"]), order_ref=str(raw["order_id"]), removed=removed, added=added,
                              actions=[str(a) for a in raw.get("available_actions") or []],
                              status=status)  # type: ignore[arg-type]

    async def schedule_changes(self, order_ref: str, meta: Mapping[str, Any] | None) -> list[ScheduleChange]:
        order_id = str((meta or {}).get("order_id") or order_ref)
        data = await self._call("GET", "/air/airline_initiated_changes", params={"order_id": order_id})
        return [self._change(c) for c in data or []]

    async def accept_change(self, change_id: str) -> ScheduleChange:
        data = await self._call("POST", f"/air/airline_initiated_changes/{change_id}/actions/accept")
        return self._change(data)

    async def itinerary(self, order_ref: str, meta: Mapping[str, Any] | None) -> list[Journey]:
        order_id = str((meta or {}).get("order_id") or order_ref)
        order = await self._call("GET", f"/air/orders/{order_id}")
        return self._journeys(order.get("slices") or [], "economy")[0]

    # ---------------------------------------------------------- operations
    async def check(self) -> str:
        """Proves the token with a cheap read; says whether it is a test or a live token."""
        await self._call("GET", "/air/airlines", params={"limit": 1})
        mode = "test mode (Duffel Airways sandbox)" if self.test_mode else "live mode"
        return f"Connected to Duffel in {mode}"
