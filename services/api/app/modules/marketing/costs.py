"""Marketing cost accrual: conversion costs (CPA) into the platform ledger.

The `marketing.post_costs` job (daily, and safe to re-run) takes every conversion with a cost that has not been
posted, and posts one transaction per channel and currency: Dr marketing_expense / Cr marketing_payable. Each event
is recorded in marketing_cost_postings so it is posted once. Partner invoicing (paying the channel) is outside this.
"""

from collections import defaultdict
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.jobs import job
from app.core.logging import get_logger
from app.core.runtime import runtime
from app.modules.ledger.service import credit, debit, post
from app.modules.whitelabel.billing import PLATFORM_TENANT

log = get_logger(__name__)


async def post_costs(uow: UnitOfWork, channel_id: UUID | None = None) -> int:
    """Post unposted conversion costs. Returns the number of ledger transactions written."""
    async with uow.system():
        rows = (await uow.execute(
            """select e.id, e.channel_id, c.code, trim(e.currency) as currency, e.cost
               from public.marketing_attribution_events e
               join public.marketing_channels c on c.id = e.channel_id
               left join public.marketing_cost_postings p on p.event_id = e.id
               where e.event_type = 'conversion' and e.cost > 0 and p.event_id is null
                 and (cast(:c as uuid) is null or e.channel_id = :c)
               order by e.occurred_at
               for update of e skip locked""", {"c": channel_id})).all()
        groups: dict[tuple[UUID, str, str], list[Any]] = defaultdict(list)
        for r in rows:
            groups[(r.channel_id, r.code, r.currency)].append(r)
        for (cid, code, currency), events in groups.items():
            total = sum((e.cost for e in events), Decimal(0))
            first = min(str(e.id) for e in events)
            txn = await post(uow, tenant_id=PLATFORM_TENANT, kind="marketing_cost",
                             external_ref=f"marketing_cost:{cid}:{currency}:{first}", currency=currency,
                             description=f"Marketing cost: {code} ({len(events)} conversions)",
                             metadata={"channel_id": str(cid), "events": len(events)},
                             lines=[debit("marketing_expense", total), credit("marketing_payable", total)])
            if txn is None:   # already posted under this reference
                continue
            await uow.execute(
                """insert into public.marketing_cost_postings (event_id, ledger_transaction_id)
                   select unnest(cast(:ids as uuid[])), :txn""", {"ids": [e.id for e in events], "txn": txn})
    return len(groups)


@job("marketing.post_costs")
async def post_costs_job() -> str:
    async with runtime().db.unit_of_work(None) as uow:
        n = await post_costs(uow)
    log.info("marketing_costs_posted", transactions=n)
    return f"{n} transactions"
