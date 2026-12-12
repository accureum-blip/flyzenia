"""Supabase JWT verification and the request Principal.

Tokens are verified against the project's JWKS (asymmetric signing keys). If the
project still uses the legacy shared secret (HS256), set SUPABASE_JWT_SECRET.
Permissions are never read from the token; only identity and tenant claims.
"""

from dataclasses import dataclass, field
from typing import Annotated, Any
from uuid import UUID

import jwt
from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.core.errors import Unauthenticated

_jwks_clients: dict[str, jwt.PyJWKClient] = {}


def _jwks_client(url: str) -> jwt.PyJWKClient:
    if url not in _jwks_clients:
        _jwks_clients[url] = jwt.PyJWKClient(url, cache_keys=True, lifespan=600)
    return _jwks_clients[url]


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: UUID
    email: str | None
    tenant_id: UUID | None
    actor_type: str | None
    partner_id: UUID | None
    aal: str | None
    claims: dict[str, Any] = field(repr=False)

    @property
    def is_platform_staff(self) -> bool:
        return self.actor_type == "platform_staff"

    @property
    def is_anonymous(self) -> bool:
        """A guest-checkout session (Supabase anonymous sign-in): books like a customer, has no login."""
        return bool(self.claims.get("is_anonymous"))

    @property
    def owner_key(self) -> str:
        """Namespace for idempotency keys and rate limits."""
        return f"user:{self.user_id}"


def _uuid_or_none(value: Any) -> UUID | None:
    try:
        return UUID(str(value)) if value else None
    except ValueError:
        return None


def decode_token(token: str, settings: Settings) -> dict[str, Any]:
    try:
        header = jwt.get_unverified_header(token)
        alg = header.get("alg")
        if alg == "HS256":
            if settings.supabase_jwt_secret is None:
                raise Unauthenticated("HS256 tokens are not accepted")
            key: Any = settings.supabase_jwt_secret.get_secret_value()
        else:
            key = _jwks_client(settings.jwks_url).get_signing_key_from_jwt(token).key
        return jwt.decode(
            token,
            key=key,
            algorithms=["HS256", "RS256", "ES256", "EdDSA"],
            audience=settings.jwt_audience,
            issuer=settings.expected_issuer,
            options={"require": ["exp", "sub", "aud"]},
        )
    except jwt.PyJWTError as exc:
        raise Unauthenticated("Invalid or expired token") from exc


def principal_from_claims(claims: dict[str, Any]) -> Principal:
    user_id = _uuid_or_none(claims.get("sub"))
    if user_id is None or claims.get("role") != "authenticated":
        raise Unauthenticated("Token is not a user session")
    if claims.get("account_status") not in (None, "active"):
        raise Unauthenticated("Account is not active")
    return Principal(
        user_id=user_id,
        email=claims.get("email"),
        tenant_id=_uuid_or_none(claims.get("tenant_id")),
        actor_type=claims.get("actor_type"),
        partner_id=_uuid_or_none(claims.get("partner_id")),
        aal=claims.get("aal"),
        claims=claims,
    )


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


async def get_optional_principal(request: Request) -> Principal | None:
    token = _bearer(request)
    if token is None:
        return None
    # JWKS fetches are blocking (cached for 10 minutes), so verify off the event loop.
    claims = await run_in_threadpool(decode_token, token, get_settings())
    return principal_from_claims(claims)


async def get_principal(principal: Annotated[Principal | None, Depends(get_optional_principal)]) -> Principal:
    if principal is None:
        raise Unauthenticated()
    return principal


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]
OptionalPrincipal = Annotated[Principal | None, Depends(get_optional_principal)]
