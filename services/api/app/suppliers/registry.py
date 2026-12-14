"""Adapter catalogue: maps a provider's `adapter` column to its implementation and describes the connection
settings each adapter needs (the console renders its "Add API connection" form from this)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, cast

from redis.asyncio import Redis

from app.suppliers.base import FlightProvider
from app.suppliers.cartrawler import CarTrawlerProvider
from app.suppliers.duffel import LIVE_URL as DUFFEL_URL
from app.suppliers.duffel import DuffelProvider
from app.suppliers.hotelbeds import TEST_URL as HOTELBEDS_TEST_URL
from app.suppliers.hotelbeds import HotelbedsProvider
from app.suppliers.mock import MockFlightProvider
from app.suppliers.mock_products import MockProductProvider
from app.suppliers.products import Product, ProductProvider
from app.suppliers.traveltek import TraveltekProvider
from app.suppliers.xml_agency import TEST_URL, XmlAgencyProvider


@dataclass(frozen=True)
class SettingField:
    key: str
    label: str
    kind: Literal["text", "url", "number", "secret", "select"] = "text"
    required: bool = False
    default: str | None = None
    help: str | None = None
    options: tuple[str, ...] = ()

    @property
    def secret(self) -> bool:
        return self.kind == "secret"


@dataclass(frozen=True)
class AdapterInfo:
    key: str
    name: str
    description: str
    fields: tuple[SettingField, ...] = field(default_factory=tuple)
    test_defaults: Mapping[str, str] = field(default_factory=dict)   # public sandbox values, if any
    product: str = "flight"           # what the connection sells: flight, hotel, car or cruise

    def split(self, values: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
        """Separate submitted values into stored settings and encrypted secrets; unknown keys are dropped."""
        settings: dict[str, Any] = {}
        secrets: dict[str, str] = {}
        for f in self.fields:
            if f.key not in values or values[f.key] in (None, ""):
                continue
            if f.secret:
                secrets[f.key] = str(values[f.key])
            elif f.kind == "number":
                settings[f.key] = int(values[f.key])
            else:
                settings[f.key] = str(values[f.key]).strip()
        return settings, secrets


ADAPTERS: dict[str, AdapterInfo] = {
    "mock": AdapterInfo(
        key="mock", name="Mock flights (development)",
        description="Deterministic fictional inventory for development and tests. Needs no credentials.",
    ),
    "xml_agency": AdapterInfo(
        key="xml_agency", name="XML.Agency (City.Travel) flights",
        description="SOAP 1.2 flight API v3.17: search, pre-book, book, ticket (ConfirmBook), void, order info and "
                    "schedule-change messages.",
        fields=(
            SettingField("base_url", "Endpoint URL", "url", True, TEST_URL,
                         "Test: http://test-api.xml.agency/SiteCity. Use the production URL from XML.Agency "
                         "to go live."),
            SettingField("api_login", "API login", "text", True),
            SettingField("api_password", "API password", "secret", True),
            SettingField("device_id", "Device ID", "text", True),
            SettingField("token_guid", "Token GUID", "secret", False, None,
                         "Leave empty for 00000000-0000-0000-0000-000000000000"),
            SettingField("currency", "Pricing currency", "select", True, "EUR", None, ("EUR", "USD", "GBP", "RUB")),
            SettingField("language", "Language", "select", True, "EN", None, ("EN", "RU", "DE")),
            SettingField("max_transfers", "Max stops per direction", "number", False, None,
                         "0 = direct flights only. Leave empty for any."),
            SettingField("preferred_airlines", "Preferred airlines", "text", False, None, "e.g. SU,LH"),
            SettingField("max_offers", "Max offers per search", "number", False, "60"),
        ),
        test_defaults={"base_url": TEST_URL, "api_login": "test", "api_password": "test", "device_id": "test",
                       "currency": "EUR", "language": "EN"},
    ),
    "duffel": AdapterInfo(
        key="duffel", name="Duffel flights",
        description="Duffel API v2 (JSON): offer search, price refresh, hold or instant orders, payment from the "
                    "Duffel balance (ticketing), order status and cancellation.",
        fields=(
            SettingField("base_url", "API URL", "url", True, DUFFEL_URL,
                         "https://api.duffel.com for both test and live; the token decides the mode."),
            SettingField("access_token", "Access token", "secret", True, None,
                         "Created in the Duffel dashboard. Test tokens start with duffel_test_."),
            SettingField("order_type", "Booking mode", "select", True, "hold",
                         "hold: seats are held and paid when the booking is ticketed. instant: paid from the "
                         "Duffel balance at booking. Offers that need instant payment are always paid at booking.",
                         ("hold", "instant")),
            SettingField("max_connections", "Max stops per direction", "number", False, None,
                         "0 = direct flights only. Leave empty for up to 1 stop (Duffel's default)."),
            SettingField("max_offers", "Max offers per search", "number", False, "60"),
            SettingField("supplier_timeout", "Airline response timeout (seconds)", "number", False, "20",
                         "How long Duffel waits for airlines during a search."),
            SettingField("webhook_secret", "Webhook secret", "secret", False, None,
                         "From the webhook you create in Duffel (Developers → Webhooks) pointing at "
                         "/v1/webhooks/suppliers/<connection code> on this API. Needed for airline schedule "
                         "changes."),
        ),
    ),
    "hotelbeds": AdapterInfo(
        key="hotelbeds", name="Hotelbeds hotels", product="hotel",
        description="Hotelbeds APItude Booking API: hotel availability, rate check, booking, booking detail and "
                    "cancellation. Rooms and rates per hotel, board types, cancellation policies, vouchers.",
        fields=(
            SettingField("base_url", "API URL", "url", True, HOTELBEDS_TEST_URL,
                         "Test: https://api.test.hotelbeds.com. Live: https://api.hotelbeds.com (after Hotelbeds "
                         "certifies the integration)."),
            SettingField("api_key", "API key", "secret", True, None, "From the Hotelbeds developer portal"),
            SettingField("secret", "Secret", "secret", True, None, "Shown with the API key"),
            SettingField("max_hotels", "Max hotels per search", "number", False, "30"),
        ),
    ),
    "cartrawler": AdapterInfo(
        key="cartrawler", name="CarTrawler car rental", product="car",
        description="CarTrawler OTA car API (JSON): availability with one-way drop-off, rate check, booking and "
                    "cancellation across the rental companies CarTrawler offers.",
        fields=(
            SettingField("base_url", "OTA JSON endpoint", "url", True, None,
                         "From your CarTrawler onboarding: the test endpoint first, the production one to go live."),
            SettingField("client_id", "Client id", "secret", True, None,
                         "The client (requestor) id CarTrawler issues to your account"),
            SettingField("target", "Environment", "select", True, "Test", None, ("Test", "Production")),
            SettingField("currency", "Pricing currency", "select", True, "EUR", None, ("EUR", "USD", "GBP")),
            SettingField("country", "Customers' country of residence", "text", True, "GB",
                         "2-letter code; rental prices and terms depend on it"),
            SettingField("language", "Language", "select", True, "EN", None, ("EN", "DE", "FR", "ES", "IT")),
            SettingField("free_cancellation_hours", "Free cancellation until (hours before pick-up)", "number",
                         False, "48", "As agreed with CarTrawler; after that a cancelled rental is not refunded."),
            SettingField("max_offers", "Max cars per search", "number", False, "40"),
        ),
    ),
    "traveltek": AdapterInfo(
        key="traveltek", name="Traveltek cruises", product="cruise",
        description="Traveltek Fusion API (JSON): sailings from a port, cabin grades with the line's deposit and "
                    "balance date, booking on a deposit (the line assigns the cabin) and cancellation.",
        fields=(
            SettingField("base_url", "API URL", "url", True, None,
                         "From your Traveltek onboarding, for example https://fusionapi.traveltek.net/0.9"),
            SettingField("sid", "Site id (sid)", "text", True, None, "The site id Traveltek sets up for your agency"),
            SettingField("username", "API username", "secret", True, None, None),
            SettingField("password", "API password", "secret", True, None, None),
            SettingField("currency", "Pricing currency", "select", True, "GBP", None, ("GBP", "EUR", "USD")),
            SettingField("max_offers", "Max cabins per search", "number", False, "40"),
        ),
    ),
    "mock_hotel": AdapterInfo(
        key="mock_hotel", name="Test hotels (development)", product="hotel",
        description="Built-in fictional hotels for trying the hotel pipeline end to end. Needs no credentials.",
    ),
    "mock_car": AdapterInfo(
        key="mock_car", name="Test car rental (development)", product="car",
        description="Built-in fictional car rentals for trying the car pipeline end to end. Needs no credentials.",
    ),
    "mock_cruise": AdapterInfo(
        key="mock_cruise", name="Test cruises (development)", product="cruise",
        description="Built-in fictional cruises for trying the cruise pipeline end to end. Needs no credentials.",
    ),
}

MOCK_PRODUCT_ADAPTERS: dict[str, Product] = {"mock_hotel": "hotel", "mock_car": "car", "mock_cruise": "cruise"}


PRODUCT_ADAPTERS = {"hotelbeds", "cartrawler", "traveltek", *MOCK_PRODUCT_ADAPTERS}


def build_product_provider(adapter: str, code: str, redis: Redis, settings: Mapping[str, Any] | None = None,
                           secrets: Mapping[str, Any] | None = None) -> ProductProvider:
    if adapter == "hotelbeds":
        return HotelbedsProvider(code, settings or {}, secrets or {}, redis=redis)
    if adapter == "cartrawler":
        return CarTrawlerProvider(code, settings or {}, secrets or {}, redis)
    if adapter == "traveltek":
        return TraveltekProvider(code, settings or {}, secrets or {}, redis)
    if adapter in MOCK_PRODUCT_ADAPTERS:
        return MockProductProvider(code, MOCK_PRODUCT_ADAPTERS[adapter], redis)
    raise ValueError(f"no hotel, car or cruise adapter registered for '{adapter}'")


def build_provider(adapter: str, code: str, redis: Redis, settings: Mapping[str, Any] | None = None,
                   secrets: Mapping[str, Any] | None = None) -> FlightProvider:
    if adapter == "mock":
        return MockFlightProvider(code, redis, secrets)
    if adapter == "xml_agency":
        return XmlAgencyProvider(code, settings or {}, secrets or {})
    if adapter == "duffel":
        return DuffelProvider(code, settings or {}, secrets or {})
    if adapter in PRODUCT_ADAPTERS:
        # Hotels, cars and cruises share the booking calls (book, retrieve, ticket, cancel, check) with flights,
        # so fulfilment and connection tests use them through this contract; search and price go through
        # build_product_provider.
        return cast(FlightProvider, build_product_provider(adapter, code, redis, settings, secrets))
    raise ValueError(f"no adapter registered for '{adapter}'")
