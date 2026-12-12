"""The operations dashboard for platform staff.

One call returns every panel the caller may see; a panel is null when the caller lacks its platform-wide
permission (bookings.read, support.read, partners.read, providers.read, payments.read). Figures cover the whole
platform, so they are computed by the backend after that check. Days are UTC.
"""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.auth import CurrentPrincipal
from app.core.db import UnitOfWork, Uow
from app.core.errors import Forbidden
from app.core.permissions import enforce_staff_mfa

router = APIRouter(prefix="/v1/admin/dashboard", tags=["admin"])

DAYS = 30


class Money(BaseModel):
    currency: str
    amount: Decimal


class Period(BaseModel):
    created: int
    ticketed: int
    cancelled: int
    revenue: list[Money]


class DayPoint(BaseModel):
    day: date
    created: int
    ticketed: int


class ChannelRow(BaseModel):
    channel: str
    created: int
    ticketed: int


class RecentBooking(BaseModel):
    id: UUID
    reference: str
    status: str
    sales_channel: str
    currency: str
    total_amount: Decimal
    created_at: datetime
    partner_name: str | None
    tenant_name: str


class Attention(BaseModel):
    supplier_failed: int
    payment_failed: int
    pending_approval: int
    refunds_due: int


class BookingsPanel(BaseModel):
    today: Period
    last_7_days: Period
    last_30_days: Period
    previous_30_days: Period
    daily: list[DayPoint]
    by_channel: list[ChannelRow]
    attention: Attention
    recent: list[RecentBooking]


class SupportPanel(BaseModel):
    open: int
    overdue: int
    unassigned: int
    urgent: int
    waiting_on_requester: int


class PartnersPanel(BaseModel):
    active: int
    awaiting_review: int
    suspended: int


class ProviderHealth(BaseModel):
    id: UUID
    name: str
    is_enabled: bool
    calls_24h: int
    success_rate: float | None
    avg_latency_ms: int | None
    last_error_at: datetime | None


class FinancePanel(BaseModel):
    open_disputes: int
    disputed: list[Money]
    refunds_pending: int
    refunds_failed: int


class Dashboard(BaseModel):
    generated_at: datetime
    bookings: BookingsPanel | None
    support: SupportPanel | None
    partners: PartnersPanel | None
    providers: list[ProviderHealth] | None
    finance: FinancePanel | None


def _money(rows: object) -> list[Money]:
    return [Money(currency=c, amount=Decimal(str(a))) for c, a in sorted((rows or {}).items())]  # type: ignore[attr-defined]


async def _period(uow: UnitOfWork, start: str, end: str = "now()") -> Period:
    r = (await uow.execute(
        f"""select count(*) filter (where created_at >= {start} and created_at < {end}) as created,
                   count(*) filter (where ticketed_at >= {start} and ticketed_at < {end}) as ticketed,
                   count(*) filter (where cancelled_at >= {start} and cancelled_at < {end}) as cancelled,
                   (select jsonb_object_agg(cur, amt) from (
                      select trim(currency) as cur, sum(total_amount) as amt from public.bookings
                      where ticketed_at >= {start} and ticketed_at < {end} group by 1) x) as revenue
            from public.bookings""")).one()
    return Period(created=r.created, ticketed=r.ticketed, cancelled=r.cancelled, revenue=_money(r.revenue))


async def _bookings(uow: UnitOfWork) -> BookingsPanel:
    today = "date_trunc('day', now() at time zone 'utc') at time zone 'utc'"
    periods = {
        "today": await _period(uow, today),
        "last_7_days": await _period(uow, "now() - interval '7 days'"),
        "last_30_days": await _period(uow, f"now() - interval '{DAYS} days'"),
        "previous_30_days": await _period(uow, f"now() - interval '{2 * DAYS} days'",
                                          f"now() - interval '{DAYS} days'"),
    }
    daily = (await uow.execute(
        f"""select d::date as day,
                   (select count(*) from public.bookings b where (b.created_at at time zone 'utc')::date = d::date)
                     as created,
                   (select count(*) from public.bookings b where (b.ticketed_at at time zone 'utc')::date = d::date)
                     as ticketed
            from generate_series((now() at time zone 'utc')::date - {DAYS - 1}, (now() at time zone 'utc')::date,
                                 interval '1 day') d order by 1""")).all()
    channels = (await uow.execute(
        f"""select sales_channel::text as channel, count(*) as created, count(ticketed_at) as ticketed
            from public.bookings where created_at >= now() - interval '{DAYS} days'
            group by 1 order by 2 desc""")).all()
    attention = (await uow.execute(
        """select count(*) filter (where status = 'supplier_failed' and updated_at >= now() - interval '7 days')
                    as supplier_failed,
                  count(*) filter (where status = 'payment_failed' and updated_at >= now() - interval '7 days')
                    as payment_failed,
                  count(*) filter (where status = 'pending_approval') as pending_approval,
                  count(*) filter (where customer_refund_status in ('pending', 'failed')) as refunds_due
           from public.bookings""")).one()
    recent = (await uow.execute(
        """select b.id, b.reference, b.status::text as status, b.sales_channel::text as sales_channel,
                  trim(b.currency) as currency, b.total_amount, b.created_at, t.name as tenant_name,
                  coalesce(p.trading_name, p.legal_name) as partner_name
           from public.bookings b join public.tenants t on t.id = b.tenant_id
           left join public.b2b_partners p on p.id = b.partner_id
           order by b.created_at desc limit 8""")).all()
    return BookingsPanel(**periods, daily=[DayPoint(**d._mapping) for d in daily],
                         by_channel=[ChannelRow(**c._mapping) for c in channels],
                         attention=Attention(**attention._mapping),
                         recent=[RecentBooking(**r._mapping) for r in recent])


async def _support(uow: UnitOfWork) -> SupportPanel:
    r = (await uow.execute(
        """select count(*) filter (where status not in ('resolved', 'closed')) as open,
                  count(*) filter (where status in ('open', 'in_progress') and sla_due_at < now()) as overdue,
                  count(*) filter (where status not in ('resolved', 'closed') and assigned_to_user_id is null)
                    as unassigned,
                  count(*) filter (where status not in ('resolved', 'closed') and priority = 'urgent') as urgent,
                  count(*) filter (where status = 'waiting_on_requester') as waiting_on_requester
           from public.support_tickets""")).one()
    return SupportPanel(**r._mapping)


async def _partners(uow: UnitOfWork) -> PartnersPanel:
    r = (await uow.execute(
        """select count(*) filter (where status = 'active') as active,
                  count(*) filter (where status = 'applied') as awaiting_review,
                  count(*) filter (where status = 'suspended') as suspended
           from public.b2b_partners""")).one()
    return PartnersPanel(**r._mapping)


async def _providers(uow: UnitOfWork) -> list[ProviderHealth]:
    rows = (await uow.execute(
        """select p.id, p.name, p.is_enabled, count(h.id) as calls_24h,
                  round(avg(h.success::int)::numeric, 4)::float as success_rate,
                  round(avg(h.latency_ms))::int as avg_latency_ms,
                  max(h.occurred_at) filter (where not h.success) as last_error_at
           from public.flight_api_providers p
           left join public.provider_health_logs h on h.provider_id = p.id
                                                  and h.occurred_at >= now() - interval '24 hours'
           group by p.id order by p.is_enabled desc, p.name""")).all()
    return [ProviderHealth(**r._mapping) for r in rows]


async def _finance(uow: UnitOfWork) -> FinancePanel:
    r = (await uow.execute(
        """select (select count(*) from public.payment_disputes where status = 'open') as open_disputes,
                  (select jsonb_object_agg(cur, amt) from (
                     select trim(currency) as cur, sum(amount) as amt from public.payment_disputes
                     where status = 'open' group by 1) x) as disputed,
                  (select count(*) from public.refunds where status = 'pending') as refunds_pending,
                  (select count(*) from public.refunds where status = 'failed'
                     and updated_at >= now() - interval '30 days') as refunds_failed""")).one()
    return FinancePanel(open_disputes=r.open_disputes, disputed=_money(r.disputed),
                        refunds_pending=r.refunds_pending, refunds_failed=r.refunds_failed)


@router.get("", response_model=Dashboard, summary="Platform-wide figures for the operations dashboard")
async def get_dashboard(principal: CurrentPrincipal, uow: Uow) -> Dashboard:
    enforce_staff_mfa(uow)
    allowed = {p: await uow.has_permission(p) for p in
               ("bookings.read", "support.read", "partners.read", "providers.read", "payments.read")}
    if not any(allowed.values()):
        raise Forbidden("The dashboard figures are for platform staff")
    async with uow.system():
        return Dashboard(
            generated_at=datetime.now().astimezone(),
            bookings=await _bookings(uow) if allowed["bookings.read"] else None,
            support=await _support(uow) if allowed["support.read"] else None,
            partners=await _partners(uow) if allowed["partners.read"] else None,
            providers=await _providers(uow) if allowed["providers.read"] else None,
            finance=await _finance(uow) if allowed["payments.read"] else None,
        )
