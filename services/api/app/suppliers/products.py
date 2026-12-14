"""Supplier contract for hotels, cars and cruises (docs/AGENCY_CRM.md, part D).

An offer is one bookable thing at one place for a period: a hotel stay (rooms and board), a car rental (pick-up and
drop-off at the same place) or a cruise cabin (sailing from a port). Booking, voucher issue and cancellation use the
same calls and result types as flights (`book`, `ticket`, `cancel` in app.suppliers.base), so payment, fulfilment,
refunds, the ledger and agency earnings work unchanged; `ticket` returns one voucher number per guest.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Literal, Protocol

from app.suppliers.base import BookingPassenger, CancellationResult, SupplierBooking

Product = Literal["hotel", "car", "cruise"]
PRODUCTS: tuple[Product, ...] = ("hotel", "car", "cruise")
# Storefront settings use plural names (tenant_settings.products); bookings and suppliers the singular.
SETTING = {"flight": "flights", "hotel": "hotels", "car": "cars", "cruise": "cruises"}


@dataclass(frozen=True)
class ProductSearchCriteria:
    product: Product
    location: str                 # 3-letter city, airport or port code
    start_date: date              # check-in, pick-up or sailing date
    end_date: date                # check-out, drop-off or return date
    adults: int = 1
    children: int = 0
    rooms: int = 1                # hotels only
    child_ages: list[int] = field(default_factory=list)   # one per child when given (suppliers price by age)
    end_location: str | None = None   # cars: drop-off place when different from pick-up (one-way rental)
    start_time: time = time(10)       # cars: pick-up time
    end_time: time = time(10)         # cars: drop-off time
    driver_age: int = 30              # cars

    @property
    def drop_off(self) -> str:
        return self.end_location or self.location


@dataclass(frozen=True)
class ProductOffer:
    provider_code: str
    offer_ref: str                # opaque, provider-specific
    product: Product
    name: str                     # hotel name, car model, ship and itinerary
    category: str                 # "4-star · Double room · Breakfast", "Compact · Automatic", "Balcony cabin"
    location: str                 # 3-letter code
    location_name: str
    start_at: datetime
    end_at: datetime
    currency: str
    total_amount: Decimal         # everything, taxes included
    taxes_amount: Decimal
    guests: dict[str, int]        # {"adult": 2, "child": 1}
    refundable: bool
    cancellation_policy: str
    expires_at: datetime
    features: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)   # supplier facts shown on the voucher
    end_location: str | None = None   # cars: a different drop-off place (one-way)
    # Cruises: paid as a deposit at booking, the balance by balance_due (supplier currency). None: pay in full.
    deposit_amount: Decimal | None = None
    balance_due: date | None = None

    @property
    def drop_off(self) -> str:
        return self.end_location or self.location

    @property
    def guest_count(self) -> int:
        return sum(self.guests.values())


class ProductProvider(Protocol):
    code: str
    product: Product

    async def search(self, criteria: ProductSearchCriteria) -> list[ProductOffer]: ...

    async def price(self, offer_ref: str) -> ProductOffer:
        """Re-validate an offer: current availability and price."""
        ...

    async def book(self, offer_ref: str, passengers: list[BookingPassenger], contact_email: str,
                   client_reference: str, contact_phone: str | None = None) -> SupplierBooking: ...

    async def retrieve(self, client_reference: str) -> SupplierBooking | None: ...

    async def ticket(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> SupplierBooking:
        """Issue the vouchers: one number per guest."""
        ...

    async def cancel(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> CancellationResult: ...

    async def check(self) -> str: ...
