"""Partner-owned customer profiles and their saved travellers (blueprint §4.2, §9.2).

Customers are shared across the whole partner: any user with customers.read in the partner
(at partner, branch or team scope) sees them; customers.manage is needed to change them.
Passport / ID numbers are encrypted before storage and only the last four characters are returned.
"""

from typing import Any
from uuid import UUID

from app.core import audit
from app.core.crypto import encrypt_pii, last4
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.modules.agency import listing
from app.modules.agency.access import Agent, require_agent
from app.modules.agency.schemas import (
    CustomerDetail,
    CustomerIn,
    CustomerOut,
    CustomerUpdate,
    TravellerIn,
    TravellerOut,
)

_CUSTOMER_SQL = """
    select c.id, c.customer_type, c.full_name, c.email::text as email, c.phone, c.notes, c.status::text as status,
           c.created_at, coalesce(u.full_name, u.email::text) as created_by_name,
           (select count(*) from public.travellers t where t.customer_id = c.id) as traveller_count,
           (select count(*) from public.bookings b where b.customer_id = c.id) as booking_count
    from public.customers c left join public.user_profiles u on u.id = c.created_by_user_id
"""

_TRAVELLER_SQL = """
    select id, title, given_name, family_name, date_of_birth, gender::text as gender, nationality, document_type,
           case when document_number_last4 is null then null else '•••• ' || document_number_last4 end
             as document_number_masked,
           document_expiry, document_country
    from public.travellers
"""


async def list_customers(uow: UnitOfWork, *, q: str | None, limit: int, offset: int) -> list[CustomerOut]:
    agent = await require_agent(uow, "customers.read")
    async with uow.system():
        rows = await uow.execute(
            _CUSTOMER_SQL + """
            where c.owner_partner_id = :pid
              and (cast(:q as text) is null or c.full_name ilike :like or c.email::text ilike :like
                   or c.phone ilike :like)
            order by c.status, lower(c.full_name) limit :limit offset :offset""",
            {"pid": agent.partner_id, "q": q, "like": f"%{q}%" if q else None, "limit": limit, "offset": offset})
    return [CustomerOut(**r._mapping) for r in rows]


async def get_customer_row(uow: UnitOfWork, agent: Agent, customer_id: UUID) -> Any:
    async with uow.system():
        row = (await uow.execute(_CUSTOMER_SQL + " where c.id = :id and c.owner_partner_id = :pid",
                                 {"id": customer_id, "pid": agent.partner_id})).first()
    if row is None:
        raise NotFound("Customer not found")
    return row


async def customer_detail(uow: UnitOfWork, customer_id: UUID) -> CustomerDetail:
    agent = await require_agent(uow, "customers.read")
    row = await get_customer_row(uow, agent, customer_id)
    async with uow.system():
        travellers = [TravellerOut(**t._mapping) for t in await uow.execute(
            _TRAVELLER_SQL + " where customer_id = :id order by family_name, given_name", {"id": customer_id})]
    # Bookings and quotes in the caller's context: they only see what their role allows.
    bookings = await listing.partner_bookings(uow, agent, customer_id=customer_id, limit=20)
    quotes = await listing.partner_quotes(uow, agent, customer_id=customer_id, limit=20)
    return CustomerDetail(**row._mapping, travellers=travellers, bookings=bookings, quotes=quotes)


async def create_customer(uow: UnitOfWork, data: CustomerIn) -> CustomerDetail:
    agent = await require_agent(uow, "customers.manage")
    async with uow.system():
        customer_id = (await uow.execute(
            """insert into public.customers (tenant_id, owner_partner_id, customer_type, full_name, email, phone, notes,
                                             created_by_user_id)
               values (:t, :p, :ct, :n, :e, :ph, :notes, :by) returning id""",
            {"t": agent.tenant_id, "p": agent.partner_id, "ct": data.customer_type, "n": data.full_name.strip(),
             "e": data.email, "ph": data.phone, "notes": data.notes, "by": agent.user_id})).scalar_one()
    await audit.record(uow, action="customer.created", resource_type="customer", resource_id=customer_id,
                       tenant_id=agent.tenant_id, metadata={"partner_id": str(agent.partner_id)})
    return await customer_detail(uow, customer_id)


async def update_customer(uow: UnitOfWork, customer_id: UUID, data: CustomerUpdate) -> CustomerDetail:
    agent = await require_agent(uow, "customers.manage")
    before = await get_customer_row(uow, agent, customer_id)
    changes: dict[str, Any] = data.model_dump(exclude_unset=True)
    if "full_name" in changes and not changes["full_name"]:
        raise Unprocessable("full_name cannot be cleared")
    if changes:
        sets = ", ".join("status = cast(:status as public.record_status)" if k == "status" else f"{k} = :{k}"
                         for k in changes)
        async with uow.system():
            await uow.execute(f"update public.customers set {sets} where id = :id", {**changes, "id": customer_id})
    await audit.record(uow, action="customer.updated", resource_type="customer", resource_id=customer_id,
                       tenant_id=agent.tenant_id,
                       before={k: getattr(before, k) for k in changes}, after=changes)
    return await customer_detail(uow, customer_id)


async def insert_traveller(uow: UnitOfWork, customer_id: UUID, data: TravellerIn) -> UUID:
    async with uow.system():
        traveller_id: UUID = (await uow.execute(
            """insert into public.travellers
                 (customer_id, title, given_name, family_name, date_of_birth, gender, nationality, document_type,
                  document_number_enc, document_number_last4, document_expiry, document_country)
               values (:c, :title, :given, :family, :dob, cast(:gender as public.gender), :nat, :dt, :enc, :l4,
                       :exp, :dc) returning id""",
            {"c": customer_id, "title": data.title, "given": data.given_name.strip(),
             "family": data.family_name.strip(), "dob": data.date_of_birth, "gender": data.gender,
             "nat": data.nationality, "dt": data.document_type, "enc": encrypt_pii(data.document_number),
             "l4": last4(data.document_number), "exp": data.document_expiry,
             "dc": data.document_country})).scalar_one()
    return traveller_id


async def add_traveller(uow: UnitOfWork, customer_id: UUID, data: TravellerIn) -> CustomerDetail:
    agent = await require_agent(uow, "customers.manage")
    await get_customer_row(uow, agent, customer_id)
    async with uow.system():
        count = (await uow.execute("select count(*) from public.travellers where customer_id = :c",
                                   {"c": customer_id})).scalar_one()
    if count >= 50:
        raise Conflict("A customer can have at most 50 saved travellers")
    traveller_id = await insert_traveller(uow, customer_id, data)
    await audit.record(uow, action="customer.traveller_added", resource_type="customer", resource_id=customer_id,
                       tenant_id=agent.tenant_id, metadata={"traveller_id": str(traveller_id)})
    return await customer_detail(uow, customer_id)


async def update_traveller(uow: UnitOfWork, customer_id: UUID, traveller_id: UUID, data: TravellerIn) -> CustomerDetail:
    """Replace a traveller's details. An omitted document number keeps the stored one."""
    agent = await require_agent(uow, "customers.manage")
    await get_customer_row(uow, agent, customer_id)
    keep_document = data.document_number is None
    async with uow.system():
        updated = (await uow.execute(
            """update public.travellers set title = :title, given_name = :given, family_name = :family,
                      date_of_birth = :dob, gender = cast(:gender as public.gender), nationality = :nat,
                      document_type = :dt, document_expiry = :exp, document_country = :dc,
                      document_number_enc = case when :keep then document_number_enc else :enc end,
                      document_number_last4 = case when :keep then document_number_last4 else :l4 end
               where id = :id and customer_id = :c returning id""",
            {"title": data.title, "given": data.given_name.strip(), "family": data.family_name.strip(),
             "dob": data.date_of_birth, "gender": data.gender, "nat": data.nationality, "dt": data.document_type,
             "exp": data.document_expiry, "dc": data.document_country, "keep": keep_document,
             "enc": encrypt_pii(data.document_number), "l4": last4(data.document_number), "id": traveller_id,
             "c": customer_id})).first()
    if updated is None:
        raise NotFound("Traveller not found")
    await audit.record(uow, action="customer.traveller_updated", resource_type="customer", resource_id=customer_id,
                       tenant_id=agent.tenant_id, metadata={"traveller_id": str(traveller_id)})
    return await customer_detail(uow, customer_id)


async def delete_traveller(uow: UnitOfWork, customer_id: UUID, traveller_id: UUID) -> CustomerDetail:
    agent = await require_agent(uow, "customers.manage")
    await get_customer_row(uow, agent, customer_id)
    async with uow.system():
        deleted = (await uow.execute("delete from public.travellers where id = :id and customer_id = :c returning id",
                                     {"id": traveller_id, "c": customer_id})).first()
    if deleted is None:
        raise NotFound("Traveller not found")
    await audit.record(uow, action="customer.traveller_removed", resource_type="customer", resource_id=customer_id,
                       tenant_id=agent.tenant_id, metadata={"traveller_id": str(traveller_id)})
    return await customer_detail(uow, customer_id)
