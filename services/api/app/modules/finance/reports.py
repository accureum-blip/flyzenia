"""Sales, supplier and partner reports (blueprint §15) over reporting.booking_facts.

Sales count bookings when they are ticketed (ticketed_at in the period), grouped per currency.
"""

from datetime import date
from typing import Any
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.errors import Forbidden
from app.modules.agency.access import Agent
from app.modules.finance.schemas import PartnerSalesRow, SalesRow, SupplierRow

PERIOD = """f.ticketed_at >= cast(:f as date) and f.ticketed_at < cast(:t as date) + 1"""

SALES_KEYS = {
    "channel": ("f.channel", "f.channel"),
    "partner": ("coalesce(f.partner_id::text, 'direct')", "coalesce(f.partner_name, 'Direct (B2C / white-label)')"),
    "provider": ("f.provider_code", "f.provider_code"),
    "product": ("f.product", "f.product"),
    "route": ("coalesce(f.route, '?')", "coalesce(f.route, '?')"),
    "day": ("to_char(f.ticketed_at at time zone 'utc', 'YYYY-MM-DD')",
            "to_char(f.ticketed_at at time zone 'utc', 'YYYY-MM-DD')"),
    "month": ("to_char(f.ticketed_at at time zone 'utc', 'YYYY-MM')",
              "to_char(f.ticketed_at at time zone 'utc', 'YYYY-MM')"),
}


async def sales(uow: UnitOfWork, group_by: str, date_from: date, date_to: date,
                channel: str | None = None, tenant_id: UUID | None = None,
                product: str | None = None) -> list[SalesRow]:
    """Platform-wide, or one tenant's (a white-label brand's own report)."""
    key, label = SALES_KEYS[group_by]
    async with uow.system():
        rows = await uow.execute(
            f"""
            select {key} as key, min({label}) as label, f.currency, count(*) as bookings,
                   sum(f.passengers) as passengers, sum(f.total_amount) as sales,
                   sum(f.base_amount + f.extras_amount) as supplier_cost,
                   sum(f.discount_amount) as discount, sum(f.promo_discount_amount) as promo_discount,
                   sum(f.markup_amount) as markup, sum(f.fees_amount) as fees,
                   sum(f.reseller_markup_amount) as reseller_markup, sum(f.agency_markup_amount) as agency_markup,
                   sum(f.commission_amount) as commission, sum(f.refunded_amount) as refunded,
                   sum(f.markup_amount + f.fees_amount - f.discount_amount - f.promo_discount_amount
                       - f.commission_amount) as platform_margin
            from reporting.booking_facts f
            where {PERIOD} and (cast(:ch as text) is null or f.channel = :ch)
              and (cast(:tenant as uuid) is null or f.tenant_id = :tenant)
              and (cast(:product as text) is null or f.product = :product)
            group by {key}, f.currency
            order by f.currency, sum(f.total_amount) desc
            """, {"f": date_from, "t": date_to, "ch": channel, "tenant": tenant_id,
                    "product": product})
        return [SalesRow(**{**r._mapping, "currency": r.currency.strip()}) for r in rows]


async def suppliers(uow: UnitOfWork, date_from: date, date_to: date) -> list[SupplierRow]:
    async with uow.system():
        rows = await uow.execute(
            """
            select f.provider_code, f.currency, count(*) as bookings,
                   count(*) filter (where f.ticketed_at is not null) as ticketed,
                   count(*) filter (where f.status = 'supplier_failed') as supplier_failed,
                   count(*) filter (where f.status = 'cancelled') as cancelled,
                   count(*) filter (where f.status = 'expired') as expired,
                   coalesce(sum(f.base_amount + f.extras_amount) filter (where f.ticketed_at is not null), 0)
                     as supplier_cost,
                   sum(f.refunded_amount) as refunded
            from reporting.booking_facts f
            where f.created_at >= cast(:f as date) and f.created_at < cast(:t as date) + 1
            group by f.provider_code, f.currency
            order by f.provider_code, f.currency
            """, {"f": date_from, "t": date_to})
        out = []
        for r in rows:
            attempts = r.ticketed + r.supplier_failed
            rate = round(r.ticketed * 100 / attempts, 1) if attempts else None
            out.append(SupplierRow(**{**r._mapping, "currency": r.currency.strip()},
                                   success_rate=rate))  # type: ignore[arg-type]
        return out


PARTNER_KEYS = {
    "agent": ("coalesce(f.booked_by_user_id::text, '-')", "coalesce(f.booked_by_name, '-')"),
    "branch": ("coalesce(f.branch_id::text, '-')", "coalesce(f.branch_name, 'No branch')"),
    "customer": ("coalesce(f.customer_id::text, '-')", "coalesce(f.customer_name, '-')"),
    "day": SALES_KEYS["day"],
    "month": SALES_KEYS["month"],
}


async def _report_scope(uow: UnitOfWork, agent: Agent) -> tuple[bool, list[Any], list[Any]]:
    """Where the caller holds reports.read in its partner: (whole partner?, branch ids, team ids)."""
    rows = (await uow.execute(
        """select m.scope_type::text as scope_type, m.scope_id from app.my_permissions() m
           where m.permission_code = 'reports.read' and m.scope_type in ('partner', 'branch', 'team')
             and app.scope_partner(m.scope_type, m.scope_id) = :p""", {"p": agent.partner_id})).all()
    if not rows:
        raise Forbidden("Missing permission 'reports.read'")
    whole = any(r.scope_type == "partner" for r in rows)
    return (whole, [r.scope_id for r in rows if r.scope_type == "branch"],
            [r.scope_id for r in rows if r.scope_type == "team"])


async def partner_sales(uow: UnitOfWork, agent: Agent, group_by: str, date_from: date,
                        date_to: date) -> list[PartnerSalesRow]:
    whole, branches, teams = await _report_scope(uow, agent)
    key, label = PARTNER_KEYS[group_by]
    async with uow.system():
        rows = await uow.execute(
            f"""
            select {key} as key, min({label}) as label, f.currency, count(*) as bookings,
                   sum(f.passengers) as passengers, sum(f.total_amount) as sales, sum(f.net_amount) as net,
                   sum(f.agency_markup_amount) as agency_markup, sum(f.commission_amount) as commission,
                   sum(f.refunded_amount) as refunded
            from reporting.booking_facts f
            where f.partner_id = :p and {PERIOD}
              and (:whole or f.branch_id = any(cast(:branches as uuid[])) or f.team_id = any(cast(:teams as uuid[])))
            group by {key}, f.currency
            order by sum(f.total_amount) desc
            """, {"p": agent.partner_id, "f": date_from, "t": date_to, "whole": whole,
                  "branches": [str(b) for b in branches], "teams": [str(t) for t in teams]})
        return [PartnerSalesRow(**{**r._mapping, "currency": r.currency.strip()}) for r in rows]
