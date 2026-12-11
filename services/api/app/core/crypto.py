"""Application-level encryption for sensitive data (passport / ID numbers, supplier credentials)."""

import json
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


@lru_cache
def _fernet() -> Fernet:
    return Fernet(get_settings().pii_encryption_key.get_secret_value().encode())


def encrypt_pii(value: str | None) -> str | None:
    if not value:
        return None
    return _fernet().encrypt(value.encode()).decode()


def decrypt_pii(token: str | None) -> str | None:
    if not token:
        return None
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("cannot decrypt value with the configured key") from exc


def last4(value: str | None) -> str | None:
    return value[-4:] if value else None


def encrypt_json(value: dict) -> str:
    """Encrypt supplier credentials and similar secrets for storage (same key as PII)."""
    return _fernet().encrypt(json.dumps(value, sort_keys=True).encode()).decode()


def decrypt_json(token: str | None) -> dict:
    if not token:
        return {}
    try:
        return json.loads(_fernet().decrypt(token.encode()))
    except InvalidToken as exc:
        raise ValueError("cannot decrypt value with the configured key") from exc
