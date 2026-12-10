"""Maps a provider's `adapter` column to its implementation."""

from redis.asyncio import Redis

from app.suppliers.base import FlightProvider
from app.suppliers.mock import MockFlightProvider


def build_provider(adapter: str, code: str, redis: Redis) -> FlightProvider:
    if adapter == "mock":
        return MockFlightProvider(code, redis)
    # Real adapters (GDS / NDC / consolidator) are added here; credentials come
    # from the secrets manager via provider_credentials.secret_ref.
    raise ValueError(f"no adapter registered for '{adapter}'")
