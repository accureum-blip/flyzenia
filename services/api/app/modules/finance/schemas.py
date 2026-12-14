from datetime import date, datetime
from decimal import Decimal
from typing import ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.money import CurrencyAmounts

InvoiceStatus = Literal["paid", "partially_paid", "open", "overdue", "credit_note", "credited"]


# ------------------------------------------------------------------ invoices --
class InvoiceSummary(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("charges", "credits", "total", "credited", "paid", "outstanding")
    id: UUID
    invoice_number: str
    partner_id: UUID
    partner_code: str
    partner_name: str
    period_from: date
    period_to: date
    issue_date: date
    due_date: date
    currency: str
    charges: Decimal
    credits: Decimal
    total: Decimal
    line_count: int
    credited: Decimal = Field(Decimal(0), description="Credit notes against this invoice")
    paid: Decimal = Field(description="Settlements applied, oldest invoice first")
    outstanding: Decimal
    status: InvoiceStatus
    days_overdue: int


class InvoiceLineOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("amount",)
    id: UUID
    booking_id: UUID | None
    booking_reference: str | None
    kind: str
    description: str
    occurred_at: datetime
    currency: str
    amount: Decimal


class CreditNoteOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("amount",)
    id: UUID
    credit_note_number: str
    invoice_id: UUID
    invoice_number: str
    currency: str
    amount: Decimal
    reason: str
    voids_invoice: bool
    created_by_name: str | None
    created_at: datetime


class CreditNoteIn(BaseModel):
    amount: Decimal | None = Field(None, gt=0, decimal_places=2,
                                   description="Leave out to void the invoice: credit everything still outstanding")
    reason: str = Field(min_length=5, max_length=500, description="Shown to the partner")


class InvoiceDetail(InvoiceSummary):
    lines: list[InvoiceLineOut]
    credit_notes: list[CreditNoteOut] = Field(default_factory=list)
    bill_to: str
    bill_to_address: dict[str, str | None]
    payment_terms_days: int


class BillingRunIn(BaseModel):
    period_to: date = Field(description="Bill credit activity up to and including this day")
    partner_id: UUID | None = Field(None, description="Only this partner; default every partner with credit")


class BillingRunOut(BaseModel):
    period_to: date
    invoices: list[InvoiceSummary]


# ------------------------------------------------------- ageing & statement --
class AgeingRow(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("current", "days_1_30", "days_31_60", "days_61_90", "days_over_90",
                                               "outstanding", "unapplied", "unbilled", "credit_used",
                                               "credit_limit")
    partner_id: UUID
    partner_code: str
    partner_name: str
    currency: str
    current: Decimal = Field(description="Invoiced, not yet due")
    days_1_30: Decimal
    days_31_60: Decimal
    days_61_90: Decimal
    days_over_90: Decimal
    outstanding: Decimal = Field(description="All unpaid invoice amounts")
    unapplied: Decimal = Field(description="Payments and credit notes not yet matched to an invoice")
    unbilled: Decimal = Field(description="Credit activity not yet invoiced")
    credit_used: Decimal = Field(description="outstanding - unapplied + unbilled")
    credit_limit: Decimal
    oldest_overdue_days: int


class StatementEntry(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("debit", "credit", "balance")
    date: date
    kind: Literal["invoice", "payment", "credit_note"]
    reference: str
    description: str
    invoice_id: UUID | None
    currency: str
    debit: Decimal
    credit: Decimal
    balance: Decimal


class AccountStatement(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("opening_balance", "closing_balance")
    partner_id: UUID
    partner_name: str
    date_from: date
    date_to: date
    currency: str
    opening_balance: Decimal = Field(description="Invoiced less paid before the period")
    entries: list[StatementEntry]
    closing_balance: Decimal
    ageing: AgeingRow


# -------------------------------------------------------- refunds & disputes --
class RefundOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("amount",)
    id: UUID
    booking_id: UUID
    booking_reference: str
    channel: str
    partner_name: str | None
    method: str
    status: str
    currency: str
    amount: Decimal
    reason: str | None
    gateway_reference: str | None
    created_at: datetime


class DisputeIn(BaseModel):
    booking_reference: str = Field(min_length=4, max_length=20)
    amount: Decimal = Field(gt=0, decimal_places=2)
    reason_code: str = Field(min_length=1, max_length=40, description="The card scheme's reason code")
    provider_reference: str | None = Field(None, max_length=100)
    note: str | None = Field(None, max_length=1000)


class DisputeResolve(BaseModel):
    outcome: Literal["won", "lost"]
    note: str | None = Field(None, max_length=1000)
    recover_from_partner: bool = Field(False, description="Lost: also charge the amount to the selling partner's "
                                                          "wallet (the booking must have been sold by a partner)")


class DisputeOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("amount",)
    id: UUID
    payment_id: UUID
    booking_id: UUID
    booking_reference: str
    partner_name: str | None
    currency: str
    amount: Decimal
    reason_code: str
    provider_reference: str | None
    status: str
    note: str | None
    opened_at: datetime
    opened_by_name: str | None
    resolved_at: datetime | None
    resolved_by_name: str | None
    resolution_note: str | None
    source: Literal["manual", "webhook"] = "manual"
    recovered_at: datetime | None = Field(None, description="When a lost chargeback was charged to the partner")
    partner_id: UUID | None = None
    recoverable: bool = False


# ------------------------------------------------------------------- reports --
SalesGroup = Literal["channel", "partner", "provider", "product", "route", "day", "month"]
PartnerSalesGroup = Literal["agent", "branch", "customer", "day", "month"]


class SalesRow(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("sales", "supplier_cost", "discount", "markup", "fees",
                                               "reseller_markup", "agency_markup", "commission", "refunded",
                                               "platform_margin", "promo_discount")
    key: str
    label: str
    currency: str
    bookings: int
    passengers: int
    sales: Decimal = Field(description="What customers paid (booking totals)")
    supplier_cost: Decimal
    discount: Decimal
    markup: Decimal
    fees: Decimal
    reseller_markup: Decimal
    agency_markup: Decimal
    commission: Decimal
    refunded: Decimal
    promo_discount: Decimal = Field(Decimal(0), description="Promo codes and offers on the platform's website")
    platform_margin: Decimal = Field(description="markup + fees - discount - promo discount - commission")


class SupplierRow(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("supplier_cost", "refunded")
    provider_code: str
    currency: str
    bookings: int = Field(description="Created in the period")
    ticketed: int
    supplier_failed: int
    cancelled: int
    expired: int
    success_rate: Decimal | None = Field(description="Ticketed / (ticketed + supplier failed), percent")
    supplier_cost: Decimal = Field(description="Of bookings ticketed, in the selling currency")
    refunded: Decimal


class PartnerSalesRow(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("sales", "net", "agency_markup", "commission", "refunded")
    key: str
    label: str
    currency: str
    bookings: int
    passengers: int
    sales: Decimal = Field(description="What your customers paid")
    net: Decimal = Field(description="What you paid the platform")
    agency_markup: Decimal
    commission: Decimal
    refunded: Decimal
