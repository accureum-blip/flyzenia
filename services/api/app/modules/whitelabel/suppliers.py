"""A brand's own supplier choice (blueprint §4.5 "brand routing").

Platform staff decide which suppliers white-label storefronts may use (channel `white_label`). Within that set a
brand admin can switch a supplier off for their storefront or change its priority. Their choices are tenant-scope
routing rows marked `brand_managed`; a tenant row that staff set is shown as locked.
"""

from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound
from app.modules.whitelabel.schemas import BrandSupplierIn, BrandSupplierOut

SQL = """
    select p.id, p.code, p.name, p.product,
           cs.is_enabled as platform_enabled,
           ts.id as setting_id, ts.is_enabled, ts.priority, ts.brand_managed,
           coalesce(ts.priority, cs.priority) as effective_priority
    from public.flight_api_providers p
    join public.provider_channel_settings cs
      on cs.provider_id = p.id and cs.scope_type = 'channel' and cs.scope_value = 'white_label'
    left join public.provider_channel_settings ts
      on ts.provider_id = p.id and ts.scope_type = 'tenant' and ts.scope_value = :t
    where p.is_enabled and cs.is_enabled
"""


def _out(r: Any) -> BrandSupplierOut:
    locked = r.setting_id is not None and not r.brand_managed
    enabled = r.is_enabled if r.setting_id is not None else True
    return BrandSupplierOut(provider_id=r.id, code=r.code, name=r.name, product=r.product, enabled=enabled,
                            priority=r.effective_priority, locked=locked, customised=r.setting_id is not None)


async def list_suppliers(uow: UnitOfWork, tenant_id: UUID) -> list[BrandSupplierOut]:
    """Suppliers this brand may use: platform blocks and suppliers for products the brand is not allowed to sell
    are left out (see app.modules.whitelabel.access)."""
    async with uow.system():
        allowed = (await uow.execute("select allowed_products from public.tenant_settings where tenant_id = :t",
                                     {"t": tenant_id})).scalar() or []
        rows = (await uow.execute(SQL + " order by p.product, effective_priority, p.code", {"t": str(tenant_id)})).all()
    product_of = {"flight": "flights", "hotel": "hotels", "car": "cars", "cruise": "cruises"}
    return [_out(r) for r in rows
            if product_of.get(r.product, r.product) in allowed
            and not (r.setting_id is not None and not r.brand_managed and not r.is_enabled)]


async def set_supplier(uow: UnitOfWork, tenant_id: UUID, provider_id: UUID, body: BrandSupplierIn) -> BrandSupplierOut:
    assert uow.principal is not None
    async with uow.system():
        r = (await uow.execute(SQL + " and p.id = :p", {"t": str(tenant_id), "p": provider_id})).first()
        if r is None:
            raise NotFound("This supplier is not available to white-label storefronts")
        if r.setting_id is not None and not r.brand_managed and not r.is_enabled:
            raise NotFound("This supplier is not available to your brand")
        if r.setting_id is not None and not r.brand_managed:
            raise Conflict("The platform has set this supplier for your brand; ask support to change it",
                           extra={"code": "set_by_platform"})
        if body.reset:
            await uow.execute("delete from public.provider_channel_settings where id = :id", {"id": r.setting_id})
        else:
            await uow.execute(
                """insert into public.provider_channel_settings
                     (provider_id, scope_type, scope_value, is_enabled, priority, updated_by, brand_managed)
                   values (:p, 'tenant', :t, :en, :pr, :by, true)
                   on conflict (provider_id, scope_type, scope_value)
                   do update set is_enabled = excluded.is_enabled, priority = excluded.priority,
                                 updated_by = excluded.updated_by""",
                {"p": provider_id, "t": str(tenant_id), "en": body.enabled,
                 "pr": body.priority if body.priority is not None else r.effective_priority,
                 "by": uow.principal.user_id})
        if not body.reset and not body.enabled:
            left = (await uow.execute(
                SQL + " and p.product = :prod and coalesce(ts.is_enabled, true)",
                {"t": str(tenant_id), "prod": r.product})).all()
            if not left:
                raise Conflict("Keep at least one supplier switched on, or your storefront cannot sell",
                               extra={"code": "last_supplier"})
        new = (await uow.execute(SQL + " and p.id = :p", {"t": str(tenant_id), "p": provider_id})).one()
    await audit.record(uow, action="tenant.supplier_changed", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, after={"provider": r.code, **body.model_dump()})
    return _out(new)
