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
    brand: str                      # e.g. "Saver", "Flex"
    refundable: bool
    change_penalty: Decimal | None
    cancel_penalty: Decimal | None  # None = non-refundable (only taxes back)
    checked_bags: int
    cabin_bags: int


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
