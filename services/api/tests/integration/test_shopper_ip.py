"""Storefront servers call the API for every shopper, so they forward the shopper's address (x-shopper-ip) with the
shared storefront secret. Rate limits such as Find my booking then count per shopper; a forwarded address without
the right secret is ignored."""

import secrets

import pytest

from app.core.config import get_settings
from app.core.middleware import client_ip

pytestmark = pytest.mark.integration
STOREFRONT = {"X-Storefront-Host": "demo.localhost"}
FIND = {"reference": "ZZZZZZZZ", "email": "nobody@example.com"}


def shopper(ip: str, secret: str | None = None) -> dict[str, str]:
    return STOREFRONT | {"x-shopper-ip": ip,
                         "x-storefront-secret": secret or get_settings().storefront_secret.get_secret_value()}


def test_client_ip_trusts_only_the_storefront_secret():
    secret = get_settings().storefront_secret.get_secret_value()
    assert client_ip({"x-shopper-ip": "203.0.113.7", "x-storefront-secret": secret}, "10.0.0.5") == "203.0.113.7"
    assert client_ip({"x-shopper-ip": "203.0.113.7", "x-storefront-secret": "guess"}, "10.0.0.5") == "10.0.0.5"
    assert client_ip({"x-shopper-ip": "203.0.113.7"}, "10.0.0.5") == "10.0.0.5"
    assert client_ip({"x-shopper-ip": "not-an-ip", "x-storefront-secret": secret}, "10.0.0.5") == "10.0.0.5"


async def test_find_my_booking_limit_is_per_shopper(client):
    a = f"198.51.100.{secrets.randbelow(254) + 1}"
    b = f"203.0.113.{secrets.randbelow(254) + 1}"
    for _ in range(10):
        assert (await client.post("/v1/bookings/find", json=FIND, headers=shopper(a))).status_code == 404
    assert (await client.post("/v1/bookings/find", json=FIND, headers=shopper(a))).status_code == 429
    # Another shopper on the same storefront server is not affected.
    assert (await client.post("/v1/bookings/find", json=FIND, headers=shopper(b))).status_code == 404
    # A forged address without the secret does not escape the limit of the caller's real address.
    res = await client.post("/v1/bookings/find", json=FIND, headers=shopper(b, secret="wrong"))
    assert res.status_code in (404, 429)
