from uuid import UUID

from app.core.db import UnitOfWork
from app.modules.sales.context import SalesContext


async def ensure_self_customer(uow: UnitOfWork, ctx: SalesContext, *, full_name: str, email: str,
                               phone: str | None) -> UUID:
    """The B2C / white-label customer record for the signed-in user in this tenant (created on first booking)."""
    assert uow.principal is not None
    async with uow.system():
        row = (await uow.execute(
            """
            insert into public.customers (tenant_id, user_id, full_name, email, phone)
            values (:t, :u, :name, :email, :phone)
            on conflict (tenant_id, user_id) where user_id is not null
            do update set phone = coalesce(public.customers.phone, excluded.phone)
            returning id
            """,
            {"t": ctx.tenant_id, "u": uow.principal.user_id, "name": full_name, "email": email, "phone": phone},
        )).first()
    assert row is not None
    return row.id


async def self_customer_id(uow: UnitOfWork, ctx: SalesContext) -> UUID | None:
    """The signed-in user's own customer record in this storefront's tenant, if they have one yet."""
    assert uow.principal is not None
    async with uow.system():
        found: UUID | None = (await uow.execute(
            "select id from public.customers where tenant_id = :t and user_id = :u",
            {"t": ctx.tenant_id, "u": uow.principal.user_id})).scalar()
    return found
