"""Payment gateway contract + mock implementation.

Real PSPs (Stripe, Adyen, Razorpay, ...) implement PaymentGateway. The card is
tokenised in the browser by the PSP's SDK; the backend only sees a token.
Every call carries an idempotency key so retries never double-charge.
"""

import json
import secrets
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from redis.asyncio import Redis


@dataclass(frozen=True)
class GatewayResult:
    success: bool
    reference: str | None
    status: str                 # authorised / captured / voided / refunded / declined
    error_code: str | None = None
    error_message: str | None = None


class PaymentGateway(Protocol):
    name: str

    async def authorise(self, *, amount: Decimal, currency: str, token: str, idempotency_key: str,
                        description: str) -> GatewayResult: ...

    async def capture(self, *, reference: str, amount: Decimal, currency: str,
                      idempotency_key: str) -> GatewayResult: ...

    async def void(self, *, reference: str, idempotency_key: str) -> GatewayResult: ...

    async def refund(self, *, reference: str, amount: Decimal, currency: str,
                     idempotency_key: str) -> GatewayResult: ...


MOCK_DECLINES = {
    "tok_decline": ("card_declined", "The card was declined."),
    "tok_insufficient_funds": ("insufficient_funds", "The card has insufficient funds."),
}


class MockGateway:
    """Test tokens: tok_visa / tok_mastercard succeed; tok_decline, tok_insufficient_funds fail."""

    name = "mock"

    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def _idempotent(self, key: str, result: GatewayResult) -> GatewayResult:
        stored = await self.redis.set(f"mockpsp:{key}", json.dumps(result.__dict__), nx=True, ex=86400)
        if not stored:
            return GatewayResult(**json.loads(str(await self.redis.get(f"mockpsp:{key}"))))
        return result

    async def authorise(self, *, amount: Decimal, currency: str, token: str, idempotency_key: str,
                        description: str) -> GatewayResult:
        if token in MOCK_DECLINES:
            code, message = MOCK_DECLINES[token]
            return await self._idempotent(idempotency_key, GatewayResult(False, None, "declined", code, message))
        if not token.startswith("tok_"):
            return await self._idempotent(idempotency_key, GatewayResult(False, None, "declined", "invalid_token",
                                                                         "Unknown payment token."))
        return await self._idempotent(idempotency_key,
                                      GatewayResult(True, f"pi_mock_{secrets.token_hex(8)}", "authorised"))

    async def capture(self, *, reference: str, amount: Decimal, currency: str, idempotency_key: str) -> GatewayResult:
        return await self._idempotent(idempotency_key, GatewayResult(True, reference, "captured"))

    async def void(self, *, reference: str, idempotency_key: str) -> GatewayResult:
        return await self._idempotent(idempotency_key, GatewayResult(True, reference, "voided"))

    async def refund(self, *, reference: str, amount: Decimal, currency: str, idempotency_key: str) -> GatewayResult:
        return await self._idempotent(idempotency_key,
                                      GatewayResult(True, f"re_mock_{secrets.token_hex(8)}", "refunded"))


def get_gateway(redis: Redis, name: str = "mock") -> PaymentGateway:
    if name == "mock":
        return MockGateway(redis)
    raise ValueError(f"unknown payment gateway {name}")
