"""Central ledger posting (blueprint §10).

post() writes one balanced double-entry transaction. It is idempotent on
`external_ref`: posting the same economic event twice is a no-op, which makes
retried jobs safe. Amounts: debit > 0, credit < 0.
"""

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core.context import get_request_info
from app.core.db import UnitOfWork
from app.core.money import ZERO

# Chart of accounts, per tenant and currency. Platform-owned unless listed in PARTNER_ACCOUNTS.
ACCOUNTS: dict[str, tuple[str, str]] = {
    "psp_clearing": ("debit", "Card payments receivable from PSP"),
    "customer_deposits": ("credit", "Customer payments for unfulfilled bookings"),
    "supplier_payable": ("credit", "Amounts owed to suppliers"),
    "markup_revenue": ("credit", "Markup revenue"),
    "fee_revenue": ("credit", "Service fee revenue"),
    "cancellation_revenue": ("credit", "Retained amounts on cancelled bookings"),
    # Phase 4: B2B commercials and partner funds
    "negotiated_discounts": ("debit", "Negotiated fare discounts given to partners"),
    # Promotions: promo codes and offers on the platform's own website
    "promotion_discounts": ("debit", "Promo code and offer discounts given to website customers"),
    "commission_expense": ("debit", "Commission earned by partners"),
    "funds_adjustments": ("debit", "Manual partner wallet adjustments"),
    "bank_clearing": ("debit", "Partner settlements received"),
    "credit_commitments": ("credit", "Partner credit held for bookings (memo)"),
    "partner_wallet": ("credit", "Partner wallet: available funds"),
    "partner_wallet_held": ("credit", "Partner wallet: funds held for bookings"),
    "partner_receivable": ("debit", "Partner credit used, awaiting settlement"),
    "partner_credit_held": ("debit", "Partner credit held for bookings (memo)"),
    "partner_earnings_payable": ("credit", "Commission and agency markup owed to the partner"),
    # Phase 7: chargebacks
    "chargeback_losses": ("debit", "Card chargebacks lost to the payment provider"),
    "credit_notes_issued": ("debit", "Credit notes given to partners against invoices"),
    # Phase 8: white-label subscriptions (platform tenant's books)
    "tenant_receivable": ("debit", "Subscription fees billed to a white-label brand, awaiting payment"),
    "subscription_revenue": ("credit", "White-label subscription revenue"),
    # Agency CRM part B: markup and service fees owed to a white-label agency (the agency's own books)
    "agency_earnings_payable": ("credit", "Markup and service fees owed to the white-label agency"),
    # Phase 9: API distribution (platform tenant's books)
    "api_receivable": ("debit", "API usage billed to an API client, awaiting payment"),
    "api_revenue": ("credit", "API subscription and usage revenue"),
    # Phase 10: marketing channel costs (CPA), accrued
    "marketing_expense": ("debit", "Marketing channel costs (CPA on ticketed bookings)"),
    "marketing_payable": ("credit", "Marketing channel costs owed to channels"),
}
PARTNER_ACCOUNTS = frozenset({"partner_wallet", "partner_wallet_held", "partner_receivable", "partner_credit_held",
                              "partner_earnings_payable"})
TENANT_ACCOUNTS = frozenset({"tenant_receivable", "agency_earnings_payable"})
API_CLIENT_ACCOUNTS = frozenset({"api_receivable"})


def _owner_type(code: str) -> str:
    if code in PARTNER_ACCOUNTS:
        return "partner"
    if code in TENANT_ACCOUNTS:
        return "tenant"
    return "api_client" if code in API_CLIENT_ACCOUNTS else "platform"


@dataclass(frozen=True)
class Line:
    account: str
    amount: Decimal   # signed: debit > 0, credit < 0
    owner_id: UUID | None = None   # the partner, for partner-owned accounts


def debit(account: str, amount: Decimal, owner_id: UUID | None = None) -> Line:
    return Line(account, amount, owner_id)


def credit(account: str, amount: Decimal, owner_id: UUID | None = None) -> Line:
    return Line(account, -amount, owner_id)


async def _account_id(uow: UnitOfWork, tenant_id: UUID, code: str, currency: str,
                      owner_id: UUID | None = None) -> UUID:
    side, name = ACCOUNTS[code]
    owner_type = _owner_type(code)
    if (owner_type != "platform") != (owner_id is not None):
        raise ValueError(f"account {code} needs {'no' if owner_type == 'platform' else 'an'} owner")
    params = {"t": tenant_id, "c": code, "cur": currency, "side": side, "name": name, "ot": owner_type,
              "oid": owner_id}
    row = (await uow.execute(
        """
        insert into public.ledger_accounts (tenant_id, code, currency, normal_side, name, owner_type, owner_id)
        values (:t, :c, :cur, cast(:side as public.ledger_side), :name, :ot, :oid)
        on conflict (tenant_id, code, currency, owner_type,
                     coalesce(owner_id, '00000000-0000-0000-0000-000000000000'::uuid)) do nothing
        returning id
        """, params)).first()
    if row:
        return row.id
    return (await uow.execute(
        "select id from public.ledger_accounts where tenant_id = :t and code = :c and currency = :cur "
        "and owner_type = :ot and owner_id is not distinct from :oid", params)).scalar_one()


def _merge(lines: list[Line]) -> list[Line]:
    """One entry per account: a debit and a credit to the same account in one posting net off."""
    out: dict[tuple[str, UUID | None], Decimal] = {}
    for ln in lines:
        out[(ln.account, ln.owner_id)] = out.get((ln.account, ln.owner_id), ZERO) + ln.amount
    return [Line(a, amt, o) for (a, o), amt in out.items() if amt != ZERO]


async def balance(uow: UnitOfWork, tenant_id: UUID, code: str, currency: str, owner_id: UUID | None = None) -> Decimal:
    """Debit-positive balance of one account (0 if it has never been used)."""
    owner_type = _owner_type(code)
    return (await uow.execute(
        """select coalesce(sum(e.amount), 0) from public.ledger_accounts a
           join public.ledger_entries e on e.account_id = a.id
           where a.tenant_id = :t and a.code = :c and a.currency = :cur and a.owner_type = :ot
             and a.owner_id is not distinct from :oid""",
        {"t": tenant_id, "c": code, "cur": currency, "ot": owner_type, "oid": owner_id})).scalar_one()


async def post(
    uow: UnitOfWork,
    *,
    tenant_id: UUID,
    kind: str,
    external_ref: str,
    description: str,
    currency: str,
    lines: list[Line],
    booking_id: UUID | None = None,
    payment_id: UUID | None = None,
    reverses: UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> UUID | None:
    """Returns the new transaction id, or None if this external_ref was already posted."""
    lines = _merge([ln for ln in lines if ln.amount != ZERO])
    if sum((ln.amount for ln in lines), ZERO) != ZERO:
        raise ValueError(f"unbalanced ledger posting {external_ref}")
    async with uow.system():
        txn = (await uow.execute(
            """
            insert into public.ledger_transactions
              (tenant_id, kind, external_ref, booking_id, payment_id, reverses_transaction_id, description,
               created_by, correlation_id, metadata)
            values (:t, :kind, :ref, :b, :p, :rev, :desc, :by, :cid, cast(:meta as jsonb))
            on conflict (external_ref) do nothing
            returning id
            """,
            {"t": tenant_id, "kind": kind, "ref": external_ref, "b": booking_id, "p": payment_id, "rev": reverses,
             "desc": description, "by": uow.principal.user_id if uow.principal else None,
             "cid": get_request_info().correlation_id, "meta": json.dumps(metadata or {})},
        )).first()
        if txn is None:
            return None
        for ln in lines:
            await uow.execute(
                "insert into public.ledger_entries (transaction_id, account_id, amount, currency) "
                "values (:txn, :acc, :amt, :cur)",
                {"txn": txn.id, "acc": await _account_id(uow, tenant_id, ln.account, currency, ln.owner_id),
                 "amt": ln.amount, "cur": currency},
            )
    return txn.id
