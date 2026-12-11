"""Signed marketing tokens.

Two kinds, both `<base64url JSON>.<base64url HMAC-SHA256>` signed with MARKETING_LINK_SECRET:

* link (`u: "link"`): a deeplink or campaign link → storefront `/r/<token>`. Carries channel `c`, campaign `k`,
  brand `t`, and either an offer `o` (deeplink; `e` = the offer's expiry), search criteria `q`, or a path `p`.
  Nothing in it can be changed without the secret, so a link can't be re-pointed at another channel or brand.
* click (`u: "click"`): the attribution cookie (`fz_attr`) the storefront keeps after a click: click id `a`,
  brand `t`, expiry `e` (end of the channel's attribution window).
"""

import base64
import hashlib
import hmac
import json
import time
from typing import Any

from app.core.config import get_settings


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _mac(body: str) -> str:
    key = get_settings().marketing_link_secret.get_secret_value().encode()
    return _b64(hmac.new(key, body.encode(), hashlib.sha256).digest())


def sign(payload: dict[str, Any]) -> str:
    body = _b64(json.dumps({k: v for k, v in payload.items() if v is not None}, separators=(",", ":"),
                           sort_keys=True).encode())
    return f"{body}.{_mac(body)}"


def verify(token: str, kind: str, *, now: float | None = None) -> dict[str, Any] | None:
    """The payload if the token is authentic, of the expected kind and not expired; else None."""
    body, _, mac = token.partition(".")
    if not body or not mac or not hmac.compare_digest(mac, _mac(body)):
        return None
    try:
        payload = json.loads(_unb64(body))
    except ValueError:
        return None
    if not isinstance(payload, dict) or payload.get("u") != kind:
        return None
    expires = payload.get("e")
    if expires is not None and (now if now is not None else time.time()) >= float(expires):
        return None
    return payload


def hash_ip(ip: str | None) -> str | None:
    """Visitor addresses are kept only as a keyed hash (unlinkable without the secret)."""
    if not ip:
        return None
    return hashlib.sha256(f"{_mac('ip')}:{ip}".encode()).hexdigest()
