"""Platform staff: onboard white-label brands and control their lifecycle (pending -> active <-> suspended)."""

from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.modules.whitelabel import billing, brands, domains, themes, users
from app.modules.whitelabel.schemas import (
    BrandUserInvite,
    StatusChange,
    SubscriptionChange,
    TenantCreate,
    TenantDetail,
    TenantSummary,
    TenantUpdate,
)


async def list_tenants(uow: UnitOfWork) -> list[TenantSummary]:
    async with uow.system():
        rows = (await uow.execute(
            """select t.id, t.code, t.name, t.kind::text as kind, t.status::text as status, t.default_currency,
                      t.created_at,
                      (select d.domain::text from public.tenant_domains d
                        where d.tenant_id = t.id and d.is_primary) as primary_domain,
                      (select p.name from public.tenant_subscriptions s join public.subscription_plans p
                         on p.id = s.plan_id where s.tenant_id = t.id and s.ends_on is null) as plan_name,
                      (select count(*) from public.bookings b where b.tenant_id = t.id
                         and b.created_at > now() - interval '30 days')::int as bookings_30d
               from public.tenants t order by t.kind, t.name""")).all()
    return [TenantSummary(**{**r._mapping, "default_currency": r.default_currency.strip()}) for r in rows]


async def create(uow: UnitOfWork, body: TenantCreate) -> TenantDetail:
    assert uow.principal is not None
    platform_host = domains.platform_domain(body.code)
    async with uow.system():
        if (await uow.execute("select 1 from public.tenants where code = :c", {"c": body.code})).first():
            raise Conflict("A brand with that code exists", extra={"code": "tenant_exists"})
        if (await uow.execute("select 1 from public.tenant_domains where domain = :d", {"d": platform_host})).first():
            raise Conflict(f"{platform_host} is already taken", extra={"code": "domain_taken"})
        if not (await uow.execute("select 1 from public.subscription_plans where code = :c and is_active",
                                  {"c": body.plan_code})).first():
            raise Unprocessable("No active plan with that code", extra={"code": "unknown_plan"})
        tid = (await uow.execute(
            """insert into public.tenants (code, name, kind, status, default_currency, legal_name, contact_email,
                                           created_by)
               values (:code, :name, 'white_label', 'pending', :cur, :legal, :email, :by) returning id""",
            {"code": body.code, "name": body.name, "cur": body.default_currency, "legal": body.legal_name,
             "email": str(body.contact_email), "by": uow.principal.user_id})).scalar_one()
        await uow.execute(
            """insert into public.tenant_branding (tenant_id, display_name, support_email, updated_by)
               values (:t, :n, :e, :by)""",
            {"t": tid, "n": body.name, "e": str(body.contact_email), "by": uow.principal.user_id})
        await uow.execute(
            "insert into public.tenant_settings (tenant_id, currencies, updated_by) values (:t, :c, :by)",
            {"t": tid, "c": [body.default_currency], "by": uow.principal.user_id})
        await uow.execute(
            """insert into public.tenant_domains (tenant_id, domain, kind, status, verified_at, is_primary, created_by)
               values (:t, :d, 'platform', 'verified', now(), true, :by)""",
            {"t": tid, "d": platform_host, "by": uow.principal.user_id})
    await audit.record(uow, action="tenant.created", resource_type="tenant", resource_id=tid, tenant_id=tid,
                       after=body.model_dump(mode="json"))
    await themes.grant(uow, tid, body.theme_ids, audit_it=False)
    await billing.subscribe(uow, tid, SubscriptionChange(plan_code=body.plan_code, trial_days=body.trial_days))
    await users.invite(uow, tid, BrandUserInvite(email=body.admin_email, full_name=body.admin_name,
                                                 role_code="tenant_admin"), as_staff=True)
    return await brands.detail(uow, tid)


async def update(uow: UnitOfWork, tenant_id: UUID, body: TenantUpdate) -> TenantDetail:
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if changes:
        if "contact_email" in changes:
            changes["contact_email"] = str(changes["contact_email"])
        async with uow.system():
            sets = ", ".join(f"{k} = :{k}" for k in changes)
            if (await uow.execute(f"update public.tenants set {sets} where id = :id returning id",
                                  {**changes, "id": tenant_id})).first() is None:
                raise NotFound("Brand not found")
        await audit.record(uow, action="tenant.updated", resource_type="tenant", resource_id=tenant_id,
                           tenant_id=tenant_id, after=changes)
    return await brands.detail(uow, tenant_id)


async def activate(uow: UnitOfWork, tenant_id: UUID) -> TenantDetail:
    d = await brands.detail(uow, tenant_id)
    if d.status == "active":
        return d
    if d.status == "closed":
        raise Conflict("This brand is closed")
    if d.go_live_blockers:
        raise Conflict("The brand cannot go live yet: " + "; ".join(d.go_live_blockers),
                       extra={"code": "not_ready", "problems": d.go_live_blockers})
    async with uow.system():
        await uow.execute(
            """update public.tenants set status = 'active', status_reason = null,
                      activated_at = coalesce(activated_at, now()) where id = :id""", {"id": tenant_id})
    await audit.record(uow, action="tenant.activated", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, before={"status": d.status})
    return await brands.detail(uow, tenant_id)


async def suspend(uow: UnitOfWork, tenant_id: UUID, body: StatusChange) -> TenantDetail:
    """Takes the storefront offline at once (domains stop resolving; the edge stops issuing certificates).
    Signed-in brand users and customers can no longer search or book there."""
    d = await brands.detail(uow, tenant_id)
    if d.kind == "platform":
        raise Conflict("The platform cannot be suspended")
    if not body.reason:
        raise Unprocessable("Give a reason", extra={"code": "reason_required"})
    if d.status != "active":
        raise Conflict(f"The brand is {d.status}")
    async with uow.system():
        await uow.execute("update public.tenants set status = 'suspended', status_reason = :r where id = :id",
                          {"r": body.reason, "id": tenant_id})
    await audit.record(uow, action="tenant.suspended", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, after={"reason": body.reason})
    return await brands.detail(uow, tenant_id)
