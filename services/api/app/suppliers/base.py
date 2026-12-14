"""Supplier adapter contract (blueprint §11.1).

Every flight inventory provider (GDS, NDC aggregator, consolidator, mock) implements
FlightProvider and returns these normalised types. Booking, ticketing and
cancellation are keyed by our own booking reference (`client_reference`) so
retries never create duplicate supplier bookings.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Protocol

Cabin = Literal["economy", "premium_economy", "business", "first"]
PassengerType = Literal["adult", "child", "infant"]


class SupplierError(Exception):
    """Base class for supplier failures."""

    code = "supplier_error"


class SupplierUnavailable(SupplierError):
    """Transient: timeout, 5xx, rate limited. Safe to retry."""

    code = "supplier_unavailable"


class SupplierPending(SupplierUnavailable):
    """The supplier accepted the request but has not finished it yet (e.g. ticketing queued). Retry later.

    Not an outage: it does not count towards the circuit breaker."""

    code = "supplier_pending"


class SupplierRejected(SupplierError):
    """Permanent: sold out, fare no longer valid, invalid passenger data."""

    code = "supplier_rejected"


class OfferNotFound(SupplierRejected):
    code = "offer_not_found"


@dataclass(frozen=True)
class FlightSearchCriteria:
    origin: str
    destination: str
    departure_date: date
    return_date: date | None
    adults: int
    children: int = 0
    infants: int = 0
    cabin: Cabin = "economy"

    @property
    def passenger_count(self) -> int:
        return self.adults + self.children + self.infants


@dataclass(frozen=True)
class Segment:
    carrier: str
    carrier_name: str
    flight_number: str
    origin: str
    destination: str
    departure_at: datetime
    arrival_at: datetime
    cabin: Cabin
    aircraft: str | None = None


@dataclass(frozen=True)
class Journey:
    origin: str
    destination: str
    departure_at: datetime
    arrival_at: datetime
    duration_minutes: int
    segments: list[Segment]


@dataclass(frozen=True)
class FareTerms:
    """The fare's rules. Penalties are in the offer's currency for the whole offer (all passengers)."""
    brand: str                      # e.g. "Saver", "Flex"
    refundable: bool
    change_penalty: Decimal | None  # None = changes not allowed
    cancel_penalty: Decimal | None  # None = non-refundable (only taxes back)
    checked_bags: int
    cabin_bags: int
    conditions_known: bool = True   # False when the supplier does not say (penalties then mean nothing)


@dataclass(frozen=True)
class SupplierOffer:
    provider_code: str
    offer_ref: str                  # opaque, provider-specific
    journeys: list[Journey]
    currency: str
    total_amount: Decimal           # all passengers, incl. taxes
    taxes_amount: Decimal
    passengers: dict[PassengerType, int]
    fare: FareTerms
    validating_carrier: str
    expires_at: datetime


@dataclass(frozen=True)
class BookingPassenger:
    passenger_type: PassengerType
    given_name: str
    family_name: str
    date_of_birth: date | None
    gender: str
    document_number: str | None = None
    document_expiry: date | None = None
    nationality: str | None = None


@dataclass(frozen=True)
class SupplierBooking:
    supplier_reference: str         # PNR / order id
    status: Literal["confirmed", "ticketed", "cancelled"]
    ticket_numbers: list[str] = field(default_factory=list)  # one per passenger once ticketed
    # Provider-specific ids needed for later calls (e.g. order id + guid). Stored on the booking and passed
    # back to ticket() and cancel(). Never contains secrets.
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CancellationResult:
    cancelled: bool
    refund_amount: Decimal          # in supplier currency
    penalty_amount: Decimal
    currency: str


class FlightProvider(Protocol):
    code: str

    async def search(self, criteria: FlightSearchCriteria) -> list[SupplierOffer]: ...

    async def price(self, offer_ref: str) -> SupplierOffer:
        """Re-validate an offer: current availability and price."""
        ...

    async def book(self, offer_ref: str, passengers: list[BookingPassenger], contact_email: str,
                   client_reference: str, contact_phone: str | None = None) -> SupplierBooking: ...

    async def retrieve(self, client_reference: str) -> SupplierBooking | None: ...

    async def ticket(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> SupplierBooking: ...

    async def cancel(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> CancellationResult: ...

    async def check(self) -> str:
        """Connection test for the console: a short human-readable result, or raise SupplierError."""
        ...


# ---------------------------------------------------------------- extras (seats and bags)
ExtraKind = Literal["bag", "seat"]


@dataclass(frozen=True)
class ExtraService:
    """One purchasable extra for one passenger, priced per unit in the supplier's currency.

    Passengers are identified by type and their position within that type ("adult 2"), matching the order the
    booking lists them in. Indexes are 0-based: journey_index is the outbound/return journey, segment_index the
    flight within it (seats only; a bag with no segment covers the whole journey)."""

    id: str
    kind: ExtraKind
    passenger_type: PassengerType
    passenger_number: int
    amount: Decimal
    currency: str
    description: str
    max_quantity: int = 1
    journey_index: int | None = None
    segment_index: int | None = None
    seat: str | None = None


@dataclass(frozen=True)
class SeatMap:
    """Cabin layout for one flight: rows of seat designators left to right; None is an aisle or no seat.

    A seat can be chosen by a passenger only if an ExtraService of kind "seat" exists for it."""

    journey_index: int
    segment_index: int
    rows: list[list[str | None]]


@dataclass(frozen=True)
class OfferExtras:
    services: list[ExtraService] = field(default_factory=list)
    seat_maps: list[SeatMap] = field(default_factory=list)


@dataclass(frozen=True)
class SelectedService:
    """An extra chosen at checkout, with the unit price the customer agreed to (supplier currency)."""

    id: str
    kind: ExtraKind
    quantity: int
    amount: Decimal
    currency: str


class ExtrasProvider(FlightProvider, Protocol):
    """Optional capability: suppliers that sell seats and bags with the booking."""

    async def extras(self, offer_ref: str) -> OfferExtras: ...

    async def book(self, offer_ref: str, passengers: list[BookingPassenger], contact_email: str,
                   client_reference: str, contact_phone: str | None = None,
                   services: list[SelectedService] | None = None) -> SupplierBooking: ...


def supports_extras(provider: FlightProvider) -> bool:
    return callable(getattr(provider, "extras", None))


# ---------------------------------------------------------------- schedule changes (airline-initiated)
ChangeStatus = Literal["pending", "accepted", "cancelled", "changed"]


@dataclass(frozen=True)
class ScheduleChange:
    """An airline's change to a booked itinerary: the journeys it removed and the ones it put in their place.

    `order_ref` is the supplier's order id or locator, matching the booking's supplier_meta order id or its
    supplier reference. `actions` lists what the supplier lets us do (e.g. "accept", "cancel", "change")."""

    id: str
    order_ref: str
    removed: list[Journey]
    added: list[Journey]
    actions: list[str] = field(default_factory=list)
    status: ChangeStatus = "pending"


@dataclass(frozen=True)
class SupplierEvent:
    """A verified webhook from a supplier. `change` is set when the event carries the change itself; otherwise
    `order_ref` says which order to look at again."""

    id: str
    type: str
    order_ref: str | None = None
    change: ScheduleChange | None = None


class WebhookRejected(SupplierError):
    """Unsigned, badly signed, stale or unreadable webhook."""

    code = "webhook_rejected"


class ScheduleChangeProvider(FlightProvider, Protocol):
    """Optional capability: suppliers that report airline schedule changes and let us accept them."""

    def parse_webhook(self, headers: Mapping[str, str], body: bytes) -> SupplierEvent: ...

    async def schedule_changes(self, order_ref: str, meta: Mapping[str, Any] | None) -> list[ScheduleChange]: ...

    async def accept_change(self, change_id: str) -> ScheduleChange: ...

    async def itinerary(self, order_ref: str, meta: Mapping[str, Any] | None) -> list[Journey]:
        """The booked journeys as the supplier holds them now."""
        ...


def supports_schedule_changes(provider: FlightProvider) -> bool:
    return callable(getattr(provider, "parse_webhook", None))
