"""Agency access, set by the master CRM (docs/AGENCY_CRM.md, part A).

Products: platform staff set `allowed_products` for a brand; the brand chooses which of those its storefront sells
(brands.update_settings refuses anything else). Removing a product here also removes it from the storefront.

Suppliers: of the suppliers allowed for white-label storefronts, staff can block one for a brand. A block is a
tenant-scope routing row with brand_managed = false and is_enabled = false, which the brand cannot change and does
not see. Allowing it again removes that row, so the brand's own on/off choice applies.
"""

from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import NotFound
from app.modules.whitelabel.brands import get_settings_row
from app.modules.whitelabel.schemas import AgencySupplierOut, BrandSettings

# Supplier product -> storefront product.
PRODUCT_OF = {"flight": "flights", "hotel": "hotels", "car": "cars", "cruise": "cruises"}

SQL = """
    select p.id, p.code, p.name, p.product, cs.priority as channel_priority,
           ts.id as setting_id, ts.is_enabled, ts.brand_managed
    from public.flight_api_providers p
    join public.provider_channel_settings cs
      on cs.provider_id = p.id and cs.scope_type = 'channel' and cs.scope_value = 'white_label'
    left join public.provider_channel_settings ts
      on ts.provider_id = p.id and ts.scope_type = 'tenant' and ts.scope_value = :t
    where p.is_enabled and cs.is_enabled
"""


def _out(r: Any) -> AgencySupplierOut:
    blocked = r.setting_id is not None and not r.brand_managed and not r.is_enabled
    return AgencySupplierOut(provider_id=r.id, code=r.code, name=r.name, product=r.product, allowed=not blocked,
                             brand_enabled=bool(r.is_enabled) if r.setting_id is not None else True)


async def set_allowed_products(uow: UnitOfWork, tenant_id: UUID, allowed: list[str]) -> BrandSettings:
    assert uow.principal is not None
    allowed = list(dict.fromkeys(allowed))
    before = await get_settings_row(uow, tenant_id)
    kept = [p for p in before.products if p in allowed] or allowed[:1]
    async with uow.system():
        await uow.execute(
            """update public.tenant_settings set allowed_products = :a, products = :p, updated_by = :by
               where tenant_id = :t""", {"a": allowed, "p": kept, "by": uow.principal.user_id, "t": tenant_id})
    after = await get_settings_row(uow, tenant_id)
    await audit.record(uow, action="tenant.allowed_products_changed", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id,
                       before={"allowed_products": before.allowed_products, "products": before.products},
                       after={"allowed_products": after.allowed_products, "products": after.products})
    return after


async def list_suppliers(uow: UnitOfWork, tenant_id: UUID) -> list[AgencySupplierOut]:
    async with uow.system():
        rows = (await uow.execute(SQL + " order by p.product, cs.priority, p.code", {"t": str(tenant_id)})).all()
    return [_out(r) for r in rows]


async def set_supplier_allowed(uow: UnitOfWork, tenant_id: UUID, provider_id: UUID, allowed: bool) -> AgencySupplierOut:
    assert uow.principal is not None
    async with uow.system():
        r = (await uow.execute(SQL + " and p.id = :p", {"t": str(tenant_id), "p": provider_id})).first()
        if r is None:
            raise NotFound("This supplier is not offered to white-label storefronts")
        if allowed:
            # Lift a platform block (or platform lock); the brand's own choice, if any, stays.
            await uow.execute(
                """delete from public.provider_channel_settings
                   where provider_id = :p and scope_type = 'tenant' and scope_value = :t and not brand_managed""",
                {"p": provider_id, "t": str(tenant_id)})
        else:
            await uow.execute(
                """insert into public.provider_channel_settings
                     (provider_id, scope_type, scope_value, is_enabled, priority, updated_by, brand_managed)
                   values (:p, 'tenant', :t, false, :pr, :by, false)
                   on conflict (provider_id, scope_type, scope_value)
                   do update set is_enabled = false, brand_managed = false, updated_by = excluded.updated_by""",
                {"p": provider_id, "t": str(tenant_id), "pr": r.channel_priority, "by": uow.principal.user_id})
        new = (await uow.execute(SQL + " and p.id = :p", {"t": str(tenant_id), "p": provider_id})).one()
    await audit.record(uow, action="tenant.supplier_access_changed", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, after={"provider": r.code, "allowed": allowed})
    return _out(new)
