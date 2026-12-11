"""Customer management for platform staff and brand admins (blueprint §7 "Customer Management").

Visibility follows RLS on public.customers (app.can_read_customer): platform staff with customers.read see every
customer; a brand admin with customers.read on a tenant sees that tenant's customers. Rows are first selected with
the caller's own rights, then enriched (tenant, partner, login, bookings) by the backend.
Changes need customers.manage at platform scope or on the customer's tenant. A self-service customer's email
belongs to their login and is not editable here. Passport / ID numbers are only ever shown masked.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, EmailStr, Field

from app.core import audit
from app.core.auth import CurrentPrincipal
from app.core.db import UnitOfWork, Uow
from app.core.errors import Forbidden, NotFound, Unprocessable
from app.core.permissions import require_permission_anywhere

router = APIRouter(prefix="/v1/admin/customers", tags=["admin"])

Source = Literal["self_service", "partner"]


class CustomerRow(BaseModel):
    id: UUID
    full_name: str
    email: str | None
    phone: str | None
    customer_type: str
    status: str
    source: Source = Field(description="self_service: signed up on a storefront; partner: created by an agency")
    tenant_id: UUID
    tenant_name: str
    partner_id: UUID | None
    partner_name: str | None
    has_login: bool
    traveller_count: int
    booking_count: int
    last_booking_at: datetime | None
    created_at: datetime


class CustomerList(BaseModel):
    items: list[CustomerRow]
    total: int


class SpendOut(BaseModel):
    currency: str
    ticketed_amount: Decimal
    bookings: int


class TravellerRow(BaseModel):
    id: UUID
    title: str | None
    given_name: str
    family_name: str
    date_of_birth: date | None
    gender: str
    nationality: str | None
    document_type: str | None
    document_number_masked: str | None
    document_expiry: date | None


class CustomerBookingRow(BaseModel):
    id: UUID
    reference: str
    status: str
    sales_channel: str
    origin: str | None
    destination: str | None
    departure_at: datetime | None
    currency: str
    total_amount: Decimal
    provider_name: str | None
    created_at: datetime


class CustomerDetailOut(CustomerRow):
    notes: str | None
    login_email: str | None
    login_last_sign_in_at: datetime | None
    created_by_name: str | None
    updated_at: datetime
    spend: list[SpendOut]
    travellers: list[TravellerRow]
    bookings: list[CustomerBookingRow]
    can_manage: bool


class CustomerPatch(BaseModel):
    full_name: str | None = Field(None, min_length=2, max_length=200)
    email: EmailStr | None = None
    phone: str | None = Field(None, max_length=40)
    notes: str | None = Field(None, max_length=4000)
    customer_type: Literal["individual", "company"] | None = None
    status: Literal["active", "suspended", "closed"] | None = None


_ROW_SQL = """
    select c.id, c.full_name, c.email::text as email, c.phone, c.customer_type, c.status::text as status,
           case when c.owner_partner_id is null then 'self_service' else 'partner' end as source,
           c.tenant_id, t.name as tenant_name, c.owner_partner_id as partner_id,
           coalesce(p.trading_name, p.legal_name) as partner_name, c.user_id is not null as has_login,
           (select count(*) from public.travellers tr where tr.customer_id = c.id) as traveller_count,
           (select count(*) from public.bookings b where b.customer_id = c.id) as booking_count,
           (select max(b.created_at) from public.bookings b where b.customer_id = c.id) as last_booking_at,
           c.created_at{extra}
    from public.customers c
    join public.tenants t on t.id = c.tenant_id
    left join public.b2b_partners p on p.id = c.owner_partner_id
"""


_DETAIL_COLUMNS = """, c.notes, c.updated_at, lu.email::text as login_email,
           au.last_sign_in_at as login_last_sign_in_at, coalesce(cu.full_name, cu.email::text) as created_by_name"""


async def _visible_ids(uow: UnitOfWork, *, q: str | None, tenant_id: UUID | None, source: Source | None,
                       status: str | None) -> list[UUID]:
    """Customers the caller may read (RLS), filtered, newest first."""
    rows = await uow.execute(
        """select c.id from public.customers c
           where (cast(:q as text) is null or c.full_name ilike :like or c.email::text ilike :like
                  or c.phone ilike :like)
             and (cast(:tenant as uuid) is null or c.tenant_id = :tenant)
             and (cast(:source as text) is null
                  or (:source = 'partner') = (c.owner_partner_id is not null))
             and (cast(:status as text) is null or c.status::text = :status)
           order by c.created_at desc""",
        {"q": q, "like": f"%{q}%" if q else None, "tenant": tenant_id, "source": source, "status": status})
    return [r.id for r in rows]


@router.get("", response_model=CustomerList, summary="Customers the caller may see, with booking activity")
async def list_customers(principal: CurrentPrincipal, uow: Uow, q: str | None = Query(None, max_length=100),
                         tenant_id: UUID | None = None, source: Source | None = None,
                         status: Literal["active", "suspended", "closed", "pending"] | None = None,
                         limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)) -> CustomerList:
    await require_permission_anywhere(uow, "customers.read")
    ids = await _visible_ids(uow, q=q, tenant_id=tenant_id, source=source, status=status)
    page = ids[offset: offset + limit]
    if not page:
        return CustomerList(items=[], total=len(ids))
    async with uow.system():
        rows = (await uow.execute(
            _ROW_SQL.format(extra="") + " where c.id = any(cast(:ids as uuid[])) order by c.created_at desc",
            {"ids": page})).mappings().all()
    return CustomerList(items=[CustomerRow(**r) for r in rows], total=len(ids))


async def _can_manage(uow: UnitOfWork, tenant_id: UUID) -> bool:
    return await uow.has_permission("customers.manage") or \
        await uow.has_permission("customers.manage", "tenant", tenant_id)


async def _detail(uow: UnitOfWork, customer_id: UUID) -> CustomerDetailOut:
    visible = (await uow.execute("select tenant_id from public.customers where id = :id", {"id": customer_id})).first()
    if visible is None:
        raise NotFound("Customer not found")
    async with uow.system():
        row = (await uow.execute(
            _ROW_SQL.format(extra=_DETAIL_COLUMNS)
            + """ left join public.user_profiles lu on lu.id = c.user_id
                  left join auth.users au on au.id = c.user_id
                  left join public.user_profiles cu on cu.id = c.created_by_user_id
                  where c.id = :id""", {"id": customer_id})).mappings().one()
        travellers = (await uow.execute(
            """select id, title, given_name, family_name, date_of_birth, gender::text as gender, nationality,
                      document_type,
                      case when document_number_last4 is null then null else '•••• ' || document_number_last4 end
                        as document_number_masked, document_expiry
               from public.travellers where customer_id = :id order by family_name, given_name""",
            {"id": customer_id})).mappings().all()
        bookings = (await uow.execute(
            """select b.id, b.reference, b.status::text as status, b.sales_channel::text as sales_channel,
                      i.origin, i.destination, i.departure_at, b.currency, b.total_amount,
                      (select f.name from public.flight_api_providers f where f.code = b.provider_code)
                        as provider_name, b.created_at
               from public.bookings b
               left join public.booking_items i on i.booking_id = b.id and i.sequence = 1
               where b.customer_id = :id order by b.created_at desc limit 200""",
            {"id": customer_id})).mappings().all()
        spend = (await uow.execute(
            """select currency, coalesce(sum(total_amount) filter (where status = 'ticketed'), 0) as ticketed_amount,
                      count(*) as bookings
               from public.bookings where customer_id = :id group by currency order by currency""",
            {"id": customer_id})).mappings().all()
    return CustomerDetailOut(**row, travellers=[TravellerRow(**t) for t in travellers],
                             bookings=[CustomerBookingRow(**b) for b in bookings],
                             spend=[SpendOut(**s) for s in spend],
                             can_manage=await _can_manage(uow, visible.tenant_id))


@router.get("/{customer_id}", response_model=CustomerDetailOut,
            summary="Customer profile with saved travellers, bookings and spend")
async def get_customer(customer_id: UUID, principal: CurrentPrincipal, uow: Uow) -> CustomerDetailOut:
    await require_permission_anywhere(uow, "customers.read")
    return await _detail(uow, customer_id)


@router.patch("/{customer_id}", response_model=CustomerDetailOut, summary="Edit a customer, or suspend / close it")
async def update_customer(customer_id: UUID, body: CustomerPatch, principal: CurrentPrincipal,
                          uow: Uow) -> CustomerDetailOut:
    await require_permission_anywhere(uow, "customers.read")
    before = await _detail(uow, customer_id)
    if not before.can_manage:
        raise Forbidden("Missing permission 'customers.manage'")
    changes: dict[str, Any] = body.model_dump(exclude_unset=True)
    if "email" in changes and before.has_login and changes["email"] != before.email:
        raise Unprocessable("This customer signs in with their email; it can only be changed from their account")
    if "full_name" in changes and not changes["full_name"]:
        raise Unprocessable("Name is required")
    if not changes:
        return before
    sets = ", ".join(f"{k} = cast(:{k} as public.record_status)" if k == "status" else f"{k} = :{k}"
                     for k in changes)
    async with uow.system():
        await uow.execute(f"update public.customers set {sets} where id = :id", {"id": customer_id, **changes})
    await audit.record(uow, action="customer.updated", resource_type="customer", resource_id=customer_id,
                       tenant_id=before.tenant_id,
                       before={k: getattr(before, k) for k in changes},
                       after={k: str(v) if v is not None else None for k, v in changes.items()})
    return await _detail(uow, customer_id)
