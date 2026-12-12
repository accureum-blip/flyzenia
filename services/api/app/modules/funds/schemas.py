from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.core.money import CurrencyAmounts


class WalletOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("balance", "held", "available")
    currency: str
    balance: Decimal = Field(description="All funds, including amounts held for bookings in progress")
    held: Decimal
    available: Decimal


class CreditOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("credit_limit", "used", "held", "available")
    currency: str
    credit_limit: Decimal
    used: Decimal = Field(description="Taken for confirmed bookings and not yet settled")
    held: Decimal
    available: Decimal
    status: Literal["active", "frozen"]
    payment_terms_days: int
    overdue_grace_days: int | None = Field(None, description="Credit pauses when an invoice is this many days "
                                                             "overdue; null never pauses")
    oldest_overdue_days: int = 0
    paused_for_overdue: bool = False


class FundsSummary(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("earnings_payable",)
    partner_id: UUID
    currency: str
    payment_methods: list[str]
    wallet: WalletOut | None = Field(description="Requires wallet.read")
    credit: CreditOut | None = Field(description="Requires credit.read; null when there is no credit facility")
    earnings_payable: Decimal | None = Field(description="Commission and markup owed to the partner")


class FundsTransactionOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("amount", "balance_after", "held_after")
    id: UUID
    account: Literal["wallet", "credit"]
    kind: str
    amount: Decimal
    currency: str
    balance_after: Decimal
    held_after: Decimal
    booking_id: UUID | None
    booking_reference: str | None
    reference: str | None
    note: str | None
    created_at: datetime
    created_by_name: str | None


class EarningOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("amount", "reversed_amount")
    id: UUID
    booking_id: UUID
    booking_reference: str
    kind: Literal["commission", "agency_markup", "reseller_markup"]
    currency: str
    amount: Decimal
    status: Literal["earned", "paid", "reversed"]
    earned_at: datetime
    paid_at: datetime | None
    reversed_at: datetime | None
    reversed_amount: Decimal | None = Field(None, description="How much was taken back on cancellation")


class EarningsStatement(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("payable", "commission_earned", "markup_earned",
                                               "reseller_markup_earned", "paid_out", "reversed")
    currency: str
    payable: Decimal
    commission_earned: Decimal
    markup_earned: Decimal
    reseller_markup_earned: Decimal = Field(description="Your markup on sales by partners below you")
    paid_out: Decimal
    reversed: Decimal
    items: list[EarningOut]


class TopUpCreate(BaseModel):
    amount: Decimal = Field(gt=0, le=Decimal("100000"), decimal_places=2)
    payment_token: str = Field(min_length=4, max_length=200, description="PSP token (mock: tok_visa, tok_decline)")


class WalletAdjustment(BaseModel):
    amount: Decimal = Field(description="Positive credits the wallet, negative debits it", decimal_places=2,
                            ge=Decimal("-1000000"), le=Decimal("1000000"))
    reason: str = Field(min_length=5, max_length=500)

    @field_validator("amount")
    @classmethod
    def _not_zero(cls, v: Decimal) -> Decimal:
        if v == 0:
            raise ValueError("amount must not be zero")
        return v


class CreditUpdate(BaseModel):
    credit_limit: Decimal = Field(ge=0, le=Decimal("10000000"), decimal_places=2)
    status: Literal["active", "frozen"] = "active"
    payment_terms_days: int = Field(30, ge=0, le=120)
    overdue_grace_days: int | None = Field(7, ge=0, le=90, description="Pause credit bookings when an invoice is "
                                                                         "this many days overdue; null never pauses")


class SettlementCreate(BaseModel):
    amount: Decimal = Field(gt=0, decimal_places=2)
    reference: str = Field(min_length=3, max_length=100, description="Bank transfer or remittance reference")
    note: str | None = Field(None, max_length=500)


class FundsMovementOut(BaseModel):
    funds_transaction_id: UUID
    summary: FundsSummary


class PayoutOut(BaseModel):
    funds_transaction_id: UUID
    amount: Decimal
    summary: FundsSummary


class ReconciliationRunOut(BaseModel):
    id: UUID
    started_at: datetime
    finished_at: datetime | None
    status: Literal["running", "ok", "mismatch", "failed"]
    checks: int
    mismatches: list[dict[str, Any]]
    triggered_by_name: str | None
