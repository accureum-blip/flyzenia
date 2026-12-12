"""API clients, their plans and keys (blueprint §4.6 "API client registration, keys, scopes, plans").

Platform staff with `api_clients.manage` register clients for an active agency or wholesaler partner, choose the
plan and suspend or reactivate them. The partner's owners and admins (`api_clients.manage` at partner scope)
manage their own clients' keys, address allowlist and webhooks.
"""

from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, NotFound, Unauthenticated, Unprocessable
from app.core.permissions import enforce_staff_mfa
from app.modules.apidist import usage
from app.modules.apidist.auth import generate_key
from app.modules.apidist.schemas import (
    ApiClientCreate,
    ApiClientDetail,
    ApiClientSummary,
    ApiClientUpdate,
    ApiKeyCreated,
    ApiKeyIn,
    ApiKeyOut,
    ApiPlanIn,
    ApiPlanOut,
    ApiPlanUpdate,
    ApiSubscriptionOut,
)
from app.modules.notifications.service import queue_email

MAX_ACTIVE_KEYS = 10
PERMISSION = "api_clients.manage"


# ------------------------------------------------------------------ access --
async def is_staff(uow: UnitOfWork) -> bool:
    return await uow.has_permission(PERMISSION)


async def require_staff(uow: UnitOfWork) -> None:
    if uow.principal is None:
        raise Unauthenticated()
    enforce_staff_mfa(uow)
    if not await is_staff(uow):
        raise Forbidden(f"Missing permission '{PERMISSION}'")


async def require_client(uow: UnitOfWork, client_id: UUID) -> Any:
    """The client, if the caller is platform staff or manages API access for the client's partner."""
    if uow.principal is None:
        raise Unauthenticated()
    enforce_staff_mfa(uow)
    async with uow.system():
        row = (await uow.execute(
            """select c.*, coalesce(p.trading_name, p.legal_name) as partner_name, p.status::text as partner_status,
                      p.currency
               from public.api_clients c join public.b2b_partners p on p.id = c.partner_id where c.id = :id""",
            {"id": client_id})).first()
    if row is None:
        raise NotFound("API client not found")
    if not (await is_staff(uow) or await uow.has_permission(PERMISSION, "partner", row.partner_id)):
        raise NotFound("API client not found")
    return row


# ------------------------------------------------------------------- plans --
PLAN_SQL = """
    select p.*, (select count(*) from public.api_subscriptions s
                 where s.plan_id = p.id and s.ends_on is null)::int as subscribers
    from public.api_plans p
"""


def _plan(r: Any) -> ApiPlanOut:
    return ApiPlanOut(**{**r._mapping, "currency": r.currency.strip()})


async def list_plans(uow: UnitOfWork) -> list[ApiPlanOut]:
    await require_staff(uow)
    async with uow.system():
        rows = (await uow.execute(PLAN_SQL + " order by p.is_active desc, p.monthly_fee")).all()
    return [_plan(r) for r in rows]


async def create_plan(uow: UnitOfWork, body: ApiPlanIn) -> ApiPlanOut:
    await require_staff(uow)
    async with uow.system():
        if (await uow.execute("select 1 from public.api_plans where code = :c", {"c": body.code})).first():
            raise Conflict("A plan with that code exists", extra={"code": "plan_exists"})
        pid = (await uow.execute(
            """insert into public.api_plans (code, name, description, currency, monthly_fee, included_requests,
                                             overage_per_1000, booking_fee, requests_per_minute, searches_per_day)
               values (:code, :name, :description, :currency, :monthly_fee, :included_requests, :overage_per_1000,
                       :booking_fee, :requests_per_minute, :searches_per_day) returning id""",
            body.model_dump())).scalar_one()
        row = (await uow.execute(PLAN_SQL + " where p.id = :id", {"id": pid})).one()
    await audit.record(uow, action="api_plan.created", resource_type="api_plan", resource_id=pid,
                       after=body.model_dump(mode="json"))
    return _plan(row)


async def update_plan(uow: UnitOfWork, plan_id: UUID, body: ApiPlanUpdate) -> ApiPlanOut:
    """Name, description and availability only: terms are copied into subscriptions, so make a new plan instead."""
    await require_staff(uow)
    changes = body.model_dump(exclude_unset=True)
    async with uow.system():
        if changes:
            sets = ", ".join(f"{k} = :{k}" for k in changes)
            await uow.execute(f"update public.api_plans set {sets} where id = :id", {**changes, "id": plan_id})
        row = (await uow.execute(PLAN_SQL + " where p.id = :id", {"id": plan_id})).first()
    if row is None:
        raise NotFound("Plan not found")
    await audit.record(uow, action="api_plan.updated", resource_type="api_plan", resource_id=plan_id, after=changes)
    return _plan(row)


# ----------------------------------------------------------- subscriptions --
SUB_SQL = """
    select s.*, p.code as plan_code, p.name as plan_name from public.api_subscriptions s
    join public.api_plans p on p.id = s.plan_id
"""


def _sub(r: Any) -> ApiSubscriptionOut:
    return ApiSubscriptionOut(**{k: v for k, v in r._mapping.items() if k in ApiSubscriptionOut.model_fields}
                              | {"currency": r.currency.strip()})


async def subscriptions(uow: UnitOfWork, client_id: UUID) -> list[ApiSubscriptionOut]:
    async with uow.system():
        rows = (await uow.execute(SUB_SQL + " where s.api_client_id = :c order by s.starts_on desc, s.created_at desc",
                                  {"c": client_id})).all()
    return [_sub(r) for r in rows]


async def _subscribe(uow: UnitOfWork, client_id: UUID, plan_code: str) -> UUID:
    """Start the plan today; the current subscription ends yesterday (or is replaced if it started today)."""
    assert uow.principal is not None
    start = datetime.now(UTC).date()
    plan = (await uow.execute("select * from public.api_plans where code = :c and is_active",
                              {"c": plan_code})).first()
    if plan is None:
        raise NotFound("No active API plan with that code")
    old = (await uow.execute("select id, starts_on from public.api_subscriptions where api_client_id = :c "
                             "and ends_on is null for update", {"c": client_id})).first()
    if old is not None:
        await uow.execute("update public.api_subscriptions set ends_on = :e where id = :id",
                          {"e": start - timedelta(days=1), "id": old.id})
    return (await uow.execute(
        """insert into public.api_subscriptions
             (api_client_id, plan_id, currency, monthly_fee, included_requests, overage_per_1000, booking_fee,
              requests_per_minute, searches_per_day, starts_on, created_by)
           values (:c, :p, :cur, :fee, :inc, :over, :bf, :rpm, :spd, :s, :by) returning id""",
        {"c": client_id, "p": plan.id, "cur": plan.currency, "fee": plan.monthly_fee, "inc": plan.included_requests,
         "over": plan.overage_per_1000, "bf": plan.booking_fee, "rpm": plan.requests_per_minute,
         "spd": plan.searches_per_day, "s": start, "by": uow.principal.user_id})).scalar_one()


async def change_plan(uow: UnitOfWork, client_id: UUID, plan_code: str) -> ApiSubscriptionOut:
    await require_staff(uow)
    await require_client(uow, client_id)
    async with uow.system():
        sid = await _subscribe(uow, client_id, plan_code)
        row = (await uow.execute(SUB_SQL + " where s.id = :id", {"id": sid})).one()
    await audit.record(uow, action="api_client.plan_changed", resource_type="api_client", resource_id=client_id,
                       after={"plan": plan_code})
    return _sub(row)


# ----------------------------------------------------------------- clients --
SUMMARY_SQL = """
    select c.id, c.name, c.partner_id, coalesce(p.trading_name, p.legal_name) as partner_name, c.status,
           c.created_at, pl.code as plan_code, pl.name as plan_name,
           (select count(*) from public.api_keys k where k.api_client_id = c.id and k.revoked_at is null
              and (k.expires_at is null or k.expires_at > now()))::int as active_keys,
           coalesce((select sum(u.requests) from public.api_usage_daily u where u.api_client_id = c.id
              and u.day >= date_trunc('month', now())::date), 0)::bigint as requests_this_month
    from public.api_clients c
    join public.b2b_partners p on p.id = c.partner_id
    left join public.api_subscriptions s on s.api_client_id = c.id and s.ends_on is null
    left join public.api_plans pl on pl.id = s.plan_id
"""


async def list_clients(uow: UnitOfWork, partner_id: UUID | None = None) -> list[ApiClientSummary]:
    """Staff: every client (or one partner's). Partner admins: their own partner's clients."""
    if uow.principal is None:
        raise Unauthenticated()
    if partner_id is None:
        await require_staff(uow)
    elif not (await is_staff(uow) or await uow.has_permission(PERMISSION, "partner", partner_id)):
        raise Forbidden(f"Missing permission '{PERMISSION}'")
    await usage.flush(uow)
    async with uow.system():
        rows = (await uow.execute(SUMMARY_SQL + " where (cast(:p as uuid) is null or c.partner_id = :p) "
                                  "order by p.legal_name, c.name", {"p": partner_id})).all()
    return [ApiClientSummary(**r._mapping) for r in rows]


def _key_out(r: Any) -> ApiKeyOut:
    status = ("revoked" if r.revoked_at is not None
              else "expired" if r.expires_at is not None and r.expires_at <= datetime.now(UTC) else "active")
    return ApiKeyOut(id=r.id, name=r.name, prefix=r.prefix, environment=r.environment, scopes=list(r.scopes),
                     expires_at=r.expires_at,
                     last_used_at=r.last_used_at, last_used_ip=str(r.last_used_ip) if r.last_used_ip else None,
                     revoked_at=r.revoked_at, created_at=r.created_at, status=status)


async def detail(uow: UnitOfWork, client_id: UUID) -> ApiClientDetail:
    c = await require_client(uow, client_id)
    history = await usage.history(uow, client_id)
    async with uow.system():
        summary = (await uow.execute(SUMMARY_SQL + " where c.id = :id", {"id": client_id})).one()
        keys = (await uow.execute("select * from public.api_keys where api_client_id = :c "
                                  "order by revoked_at nulls first, created_at desc", {"c": client_id})).all()
        sub = (await uow.execute(SUB_SQL + " where s.api_client_id = :c and s.ends_on is null",
                                 {"c": client_id})).first()
    return ApiClientDetail(
        **summary._mapping, contact_email=str(c.contact_email), status_reason=c.status_reason,
        allowed_ips=[str(n) for n in c.allowed_ips or []], partner_status=c.partner_status,
        subscription=_sub(sub) if sub else None, keys=[_key_out(k) for k in keys], usage=history)


async def create_client(uow: UnitOfWork, body: ApiClientCreate) -> ApiClientDetail:
    await require_staff(uow)
    assert uow.principal is not None
    async with uow.system():
        partner = (await uow.execute(
            """select id, tenant_id, status::text as status, partner_type::text as partner_type
               from public.b2b_partners where id = :p""", {"p": body.partner_id})).first()
        if partner is None:
            raise NotFound("Partner not found")
        if partner.status != "active":
            raise Unprocessable("API access is only for active partners", extra={"code": "partner_inactive"})
        if partner.partner_type not in ("agency", "wholesaler"):
            raise Unprocessable("API access is for agencies and wholesalers", extra={"code": "partner_type"})
        if (await uow.execute("select 1 from public.api_clients where partner_id = :p and name = :n",
                              {"p": partner.id, "n": body.name.strip()})).first():
            raise Conflict("This partner already has an API client with that name", extra={"code": "client_exists"})
        customer_id = (await uow.execute(
            """insert into public.customers (tenant_id, owner_partner_id, customer_type, full_name, email,
                                             created_by_user_id)
               values (:t, :p, 'company', :n, :e, :by) returning id""",
            {"t": partner.tenant_id, "p": partner.id, "n": f"API: {body.name.strip()}", "e": body.contact_email,
             "by": uow.principal.user_id})).scalar_one()
        client_id = (await uow.execute(
            """insert into public.api_clients (tenant_id, partner_id, customer_id, name, contact_email, allowed_ips,
                                               created_by)
               values (:t, :p, :cust, :n, :e, cast(:ips as cidr[]), :by) returning id""",
            {"t": partner.tenant_id, "p": partner.id, "cust": customer_id, "n": body.name.strip(),
             "e": body.contact_email, "ips": body.allowed_ips, "by": uow.principal.user_id})).scalar_one()
        await _subscribe(uow, client_id, body.plan_code)
    await audit.record(uow, action="api_client.created", resource_type="api_client", resource_id=client_id,
                       after=body.model_dump(mode="json"))
    return await detail(uow, client_id)


async def update_client(uow: UnitOfWork, client_id: UUID, body: ApiClientUpdate) -> ApiClientDetail:
    await require_client(uow, client_id)
    changes = body.model_dump(exclude_unset=True)
    if changes:
        sets = ", ".join(f"{k} = cast(:{k} as cidr[])" if k == "allowed_ips" else f"{k} = :{k}" for k in changes)
        async with uow.system():
            await uow.execute(f"update public.api_clients set {sets} where id = :id", {**changes, "id": client_id})
        await audit.record(uow, action="api_client.updated", resource_type="api_client", resource_id=client_id,
                           after=changes)
    return await detail(uow, client_id)


async def set_status(uow: UnitOfWork, client_id: UUID, active: bool, reason: str | None) -> ApiClientDetail:
    """Suspending blocks every key at once; reactivating restores them (revoked keys stay revoked)."""
    await require_staff(uow)
    await require_client(uow, client_id)
    async with uow.system():
        await uow.execute("update public.api_clients set status = :s, status_reason = :r where id = :id",
                          {"s": "active" if active else "suspended", "r": None if active else reason,
                           "id": client_id})
    await audit.record(uow, action="api_client.reactivated" if active else "api_client.suspended",
                       resource_type="api_client", resource_id=client_id, metadata={"reason": reason})
    return await detail(uow, client_id)


# -------------------------------------------------------------------- keys --
async def create_key(uow: UnitOfWork, client_id: UUID, body: ApiKeyIn) -> ApiKeyCreated:
    c = await require_client(uow, client_id)
    assert uow.principal is not None
    if c.status != "active":
        raise Conflict("The API client is suspended", extra={"code": "client_suspended"})
    expires = (datetime.combine(body.expires_on + timedelta(days=1), time.min, tzinfo=UTC)
               if body.expires_on else None)
    if expires is not None and expires <= datetime.now(UTC):
        raise Unprocessable("The expiry date must be today or later")
    key, prefix, digest = generate_key(body.environment)
    scopes = sorted(set(body.scopes))
    async with uow.system():
        active = (await uow.execute(
            "select count(*) from public.api_keys where api_client_id = :c and revoked_at is null "
            "and (expires_at is null or expires_at > now())", {"c": client_id})).scalar_one()
        if active >= MAX_ACTIVE_KEYS:
            raise Conflict(f"A client can have at most {MAX_ACTIVE_KEYS} active keys; revoke one first",
                           extra={"code": "key_limit"})
        row = (await uow.execute(
            """insert into public.api_keys
                 (api_client_id, name, prefix, key_hash, scopes, expires_at, created_by, environment)
               values (:c, :n, :prefix, :h, cast(:scopes as text[]), :exp, :by, :env) returning *""",
            {"c": client_id, "n": body.name.strip(), "prefix": prefix, "h": digest, "scopes": scopes,
             "exp": expires, "by": uow.principal.user_id, "env": body.environment})).one()
    await audit.record(uow, action="api_key.created", resource_type="api_client", resource_id=client_id,
                       after={"key_id": str(row.id), "prefix": prefix, "scopes": scopes,
                              "environment": body.environment,
                              "expires_at": expires.isoformat() if expires else None})
    await queue_email(uow, tenant_id=c.tenant_id, template="api_key_created", recipient=str(c.contact_email),
                      payload={"client": c.name, "key_name": row.name, "prefix": prefix, "scopes": ", ".join(scopes),
                               "by": uow.principal.email or "a console user"},
                      dedupe_key=f"api_key_created:{row.id}")
    return ApiKeyCreated(**_key_out(row).model_dump(), key=key)


async def revoke_key(uow: UnitOfWork, client_id: UUID, key_id: UUID) -> ApiKeyOut:
    await require_client(uow, client_id)
    assert uow.principal is not None
    async with uow.system():
        row = (await uow.execute(
            """update public.api_keys set revoked_at = coalesce(revoked_at, now()),
                                          revoked_by = coalesce(revoked_by, :by)
               where id = :k and api_client_id = :c returning *""",
            {"k": key_id, "c": client_id, "by": uow.principal.user_id})).first()
    if row is None:
        raise NotFound("Key not found")
    await audit.record(uow, action="api_key.revoked", resource_type="api_client", resource_id=client_id,
                       after={"key_id": str(key_id), "prefix": row.prefix})
    return _key_out(row)
