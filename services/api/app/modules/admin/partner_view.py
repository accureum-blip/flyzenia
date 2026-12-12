"""Staff look into a partner's account (read-only): what the partner's own users see, without signing in as them.

* GET /v1/admin/partners/{id}/activity: recent bookings, quotes, customers and open support tickets
* GET /v1/admin/partners/{id}/corporate: a corporate customer's set-up (cost centres, policies, departments,
  approval rules, users), its travellers, waiting approvals and approval cover

Both need partners.read. Nothing here changes data; staff act through the partner's own users or support.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.auth import CurrentPrincipal
from app.core.db import UnitOfWork, Uow
from app.core.errors import NotFound, Unprocessable
from app.core.money import CurrencyAmounts
from app.core.permissions import require_permission
from app.modules.corporate import setup
from app.modules.corporate.delegations import DELEGATION_SQL, DelegationOut
from app.modules.corporate.schemas import SetupOut

router = APIRouter(prefix="/v1/admin/partners", tags=["partners-admin"])


class ActivityBooking(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("total_amount",)
    id: UUID
    reference: str
    status: str
    route: str
    departure_at: datetime | None
    customer_name: str | None
    booked_by_name: str | None
    currency: str
    total_amount: Decimal
    created_at: datetime


class ActivityQuote(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("total_amount",)
    id: UUID
    reference: str
    status: str
    customer_name: str
    created_by_name: str | None
    currency: str
    total_amount: Decimal
    valid_until: datetime
    created_at: datetime


class ActivityCustomer(BaseModel):
    id: UUID
    full_name: str
    email: str | None
    status: str
    bookings: int
    created_at: datetime


class ActivityTicket(BaseModel):
    id: UUID
    reference: str
    subject: str
    category: str
    status: str
    created_at: datetime


class ActivityCounts(BaseModel):
    bookings_30d: int
    awaiting_payment: int
    in_progress: int
    open_quotes: int
    customers: int
    open_tickets: int


class PartnerActivity(BaseModel):
    partner_id: UUID
    partner_name: str
    partner_type: str
    currency: str
    counts: ActivityCounts
    bookings: list[ActivityBooking]
    quotes: list[ActivityQuote]
    customers: list[ActivityCustomer]
    tickets: list[ActivityTicket]


class PendingApproval(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("total_amount",)
    id: UUID
    booking_reference: str
    employee_name: str
    approver_name: str | None
    in_policy: bool
    currency: str
    total_amount: Decimal
    expires_at: datetime
    created_at: datetime


class CorporateView(SetupOut):
    employees_active: int
    employees_inactive: int
    pending_approvals: list[PendingApproval]
    delegations: list[DelegationOut]


async def _partner(uow: UnitOfWork, partner_id: UUID) -> Any:
    await require_permission(uow, "partners.read")
    async with uow.system():
        p = (await uow.execute(
            "select id, coalesce(trading_name, legal_name) as name, partner_type::text as partner_type, currency "
            "from public.b2b_partners where id = :id", {"id": partner_id})).first()
    if p is None:
        raise NotFound("Partner not found")
    return p


@router.get("/{partner_id}/activity", response_model=PartnerActivity,
            summary="Staff view of a partner's recent bookings, quotes, customers and tickets (read-only)")
async def partner_activity(partner_id: UUID, principal: CurrentPrincipal, uow: Uow) -> PartnerActivity:
    p = await _partner(uow, partner_id)
    args = {"p": partner_id}
    async with uow.system():
        counts = (await uow.execute(
            """select (select count(*) from public.bookings where partner_id = :p
                        and created_at > now() - interval '30 days') as bookings_30d,
                      (select count(*) from public.bookings where partner_id = :p
                        and status in ('pending_payment', 'pending_approval')) as awaiting_payment,
                      (select count(*) from public.bookings where partner_id = :p
                        and status in ('payment_authorised', 'confirmed')) as in_progress,
                      (select count(*) from public.quotes where partner_id = :p and status in ('open', 'sent')
                        and valid_until > now()) as open_quotes,
                      (select count(*) from public.customers where owner_partner_id = :p
                        and status = 'active') as customers,
                      (select count(*) from public.support_tickets where partner_id = :p
                        and status in ('open', 'in_progress', 'waiting_on_requester')) as open_tickets""",
            args)).mappings().one()
        bookings = (await uow.execute(
            """select b.id, b.reference, b.status::text as status, b.currency, b.total_amount, b.created_at,
                      coalesce((select string_agg(i.origin || '→' || i.destination, ', ' order by i.sequence)
                                from public.booking_items i where i.booking_id = b.id), '') as route,
                      (select min(i.departure_at) from public.booking_items i where i.booking_id = b.id)
                        as departure_at,
                      c.full_name as customer_name, coalesce(u.full_name, u.email::text) as booked_by_name
               from public.bookings b
               left join public.customers c on c.id = b.customer_id
               left join public.user_profiles u on u.id = b.booked_by_user_id
               where b.partner_id = :p order by b.created_at desc limit 25""", args)).mappings().all()
        quotes = (await uow.execute(
            """select q.id, q.reference, case when q.status in ('open', 'sent') and q.valid_until <= now()
                        then 'expired' else q.status::text end as status, c.full_name as customer_name,
                      coalesce(u.full_name, u.email::text) as created_by_name, q.currency, q.total_amount,
                      q.valid_until, q.created_at
               from public.quotes q join public.customers c on c.id = q.customer_id
               left join public.user_profiles u on u.id = q.created_by_user_id
               where q.partner_id = :p order by q.created_at desc limit 25""", args)).mappings().all()
        customers = (await uow.execute(
            """select c.id, c.full_name, c.email::text as email, c.status::text as status, c.created_at,
                      (select count(*) from public.bookings b where b.customer_id = c.id) as bookings
               from public.customers c where c.owner_partner_id = :p
               order by c.created_at desc limit 25""", args)).mappings().all()
        tickets = (await uow.execute(
            """select id, reference, subject, category, status::text as status, created_at
               from public.support_tickets where partner_id = :p order by created_at desc limit 10""",
            args)).mappings().all()
    return PartnerActivity(
        partner_id=p.id, partner_name=p.name, partner_type=p.partner_type, currency=p.currency.strip(),
        counts=ActivityCounts(**counts), bookings=[ActivityBooking(**r) for r in bookings],
        quotes=[ActivityQuote(**r) for r in quotes], customers=[ActivityCustomer(**r) for r in customers],
        tickets=[ActivityTicket(**r) for r in tickets])


@router.get("/{partner_id}/corporate", response_model=CorporateView,
            summary="Staff view of a corporate customer's travel set-up (read-only)")
async def corporate_view(partner_id: UUID, principal: CurrentPrincipal, uow: Uow) -> CorporateView:
    p = await _partner(uow, partner_id)
    if p.partner_type != "corporate":
        raise Unprocessable("This partner is not a corporate customer", extra={"code": "not_corporate"})
    pid, cur = p.id, p.currency.strip()
    async with uow.system():
        emp = (await uow.execute(
            "select count(*) filter (where status = 'active') as active, "
            "count(*) filter (where status <> 'active') as inactive "
            "from public.corporate_employees where partner_id = :p", {"p": pid})).mappings().one()
        pending = (await uow.execute(
            """select a.id, b.reference as booking_reference, t.given_name || ' ' || t.family_name as employee_name,
                      coalesce(ap.full_name, ap.email::text) as approver_name, a.in_policy, b.currency,
                      b.total_amount, a.expires_at, a.created_at
               from public.corporate_booking_approvals a
               join public.bookings b on b.id = a.booking_id
               join public.corporate_employees e on e.id = a.employee_id
               join public.travellers t on t.id = e.traveller_id
               left join public.user_profiles ap on ap.id = a.approver_user_id
               where a.partner_id = :p and a.status = 'pending' order by a.expires_at limit 50""",
            {"p": pid})).mappings().all()
        delegations = (await uow.execute(
            DELEGATION_SQL + " where d.partner_id = :p and d.revoked_at is null and d.ends_at > now() "
                             "order by d.starts_at", {"p": pid})).all()
    return CorporateView(
        partner_id=pid, company_name=p.name, currency=cur, can_manage=False,
        cost_centres=await setup.cost_centres(uow, pid), policies=await setup.policies(uow, pid, cur),
        departments=await setup.departments(uow, pid), approval_rules=await setup.approval_rules(uow, pid, cur),
        users=await setup.company_users(uow, pid), employees_active=emp["active"],
        employees_inactive=emp["inactive"], pending_approvals=[PendingApproval(**r) for r in pending],
        delegations=[DelegationOut(**r._mapping) for r in delegations])
