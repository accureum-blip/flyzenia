"""Client addresses behind the load balancer: X-Forwarded-For is believed only from the trusted proxy networks
(FORWARDED_ALLOW_IPS), and the client is the address the load balancer added, not one the caller wrote."""

import pytest
from pydantic import SecretStr, ValidationError
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core.config import Settings

PROD = {"environment": "production", "pii_encryption_key": SecretStr("x" * 44),
        "marketing_link_secret": SecretStr("m" * 48), "storefront_secret": SecretStr("s" * 48),
        "jobs_mode": "celery", "domain_verification": "dns"}


async def client_seen(trusted: str, peer: str, forwarded: str | None) -> str:
    seen: dict[str, str] = {}

    async def app(scope, receive, send):
        seen["host"] = scope["client"][0]

    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    await ProxyHeadersMiddleware(app, trusted_hosts=trusted)(
        {"type": "http", "client": (peer, 1234), "headers": headers, "scheme": "http"}, None, None)
    return seen["host"]


async def test_vpc_trust_takes_the_address_the_load_balancer_added():
    # The caller wrote 1.2.3.4; the ALB (10.20.x.x) appended the real address 198.51.100.9.
    assert await client_seen("10.20.0.0/16", "10.20.1.5", "1.2.3.4, 198.51.100.9") == "198.51.100.9"
    # Direct callers from outside the VPC are not trusted at all.
    assert await client_seen("10.20.0.0/16", "203.0.113.7", "1.2.3.4") == "203.0.113.7"
    # With "*" the forged leftmost address wins, which is why it is refused outside local/test.
    assert await client_seen("*", "10.20.1.5", "1.2.3.4, 198.51.100.9") == "1.2.3.4"


def test_wildcard_trust_refused_outside_local():
    with pytest.raises(ValidationError, match="FORWARDED_ALLOW_IPS"):
        Settings(**PROD, forwarded_allow_ips="*", _env_file=None)
    assert Settings(**PROD, forwarded_allow_ips="10.20.0.0/16", _env_file=None).forwarded_allow_ips == "10.20.0.0/16"
    assert Settings(forwarded_allow_ips="*", _env_file=None).forwarded_allow_ips == "*"   # local: allowed
    with pytest.raises(ValidationError):
        Settings(forwarded_allow_ips="not-a-network", _env_file=None)
