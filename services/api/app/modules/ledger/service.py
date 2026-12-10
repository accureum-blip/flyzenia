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

# Chart of accounts (platform-owned, per tenant and currency).
ACCOUNTS: dict[str, tuple[str, str]] = {
    "psp_clearing": ("debit", "Card payments receivable from PSP"),
    "customer_deposits": ("credit", "Customer payments for unfulfilled bookings"),
    "supplier_payable": ("credit", "Amounts owed to suppliers"),
    "markup_revenue": ("credit", "Markup revenue"),
    "fee_revenue": ("credit", "Service fee revenue"),
    "cancellation_revenue": ("credit", "Retained amounts on cancelled bookings"),
}


@dataclass(frozen=True)
class Line:
    account: str
    amount: Decimal   # signed: debit > 0, credit < 0


def debit(account: str, amount: Decimal) -> Line:
    return Line(account, amount)


def credit(account: str, amount: Decimal) -> Line:
    return Line(account, -amount)


async def _account_id(uow: UnitOfWork, tenant_id: UUID, code: str, currency: str) -> UUID:
    side, name = ACCOUNTS[code]
    row = (await uow.execute(
        """
        insert into public.ledger_accounts (tenant_id, code, currency, normal_side, name)
        values (:t, :c, :cur, cast(:side as public.ledger_side), :name)
        on conflict (tenant_id, code, currency, owner_type,
                     coalesce(owner_id, '00000000-0000-0000-0000-000000000000'::uuid)) do nothing
        returning id
        """, {"t": tenant_id, "c": code, "cur": currency, "side": side, "name": name})).first()
    if row:
        return row.id
    return (await uow.execute(
        "select id from public.ledger_accounts where tenant_id = :t and code = :c and currency = :cur "
        "and owner_type = 'platform'", {"t": tenant_id, "c": code, "cur": currency})).scalar_one()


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
    lines = [ln for ln in lines if ln.amount != ZERO]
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
                {"txn": txn.id, "acc": await _account_id(uow, tenant_id, ln.account, currency),
                 "amt": ln.amount, "cur": currency},
            )
    return txn.id
