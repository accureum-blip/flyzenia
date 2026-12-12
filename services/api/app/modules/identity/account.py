"""The signed-in user's own account: profile, password, roles and recent changes.

Two-factor enrolment and signing out other sessions use Supabase Auth directly from the console. Changing the
password needs the current one (checked with Supabase, never stored or logged); it is rate limited per user, audited
and confirmed by email.
"""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field, field_validator

from app.core import audit, ratelimit
from app.core.auth import CurrentPrincipal
from app.core.db import UnitOfWork, Uow
from app.core.errors import NotFound, Unprocessable
from app.core.supabase_admin import set_password, verify_password
from app.modules.admin.users import SCOPE_LABEL_SQL
from app.modules.notifications.service import queue_email

router = APIRouter(prefix="/v1/me", tags=["identity"])

MIN_PASSWORD = 10


class MyRole(BaseModel):
    role_name: str
    scope_type: str
    scope_label: str
    granted_at: datetime
    expires_at: datetime | None
    permissions: list[str]


class MyChange(BaseModel):
    occurred_at: datetime
    action: str
    resource_type: str
    resource_id: str | None
    ip_address: str | None


class Account(BaseModel):
    id: Any
    email: str | None
    full_name: str | None
    phone: str | None
    actor_type: str
    tenant_name: str
    partner_name: str | None
    created_at: datetime
    last_sign_in_at: datetime | None
    password_changed_at: datetime | None = Field(description="Last change made from this page")
    mfa_factors: int
    roles: list[MyRole]
    recent_changes: list[MyChange] = Field(description="The latest changes you made, newest first")


class ProfileIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    phone: str | None = Field(None, max_length=30, pattern=r"^\+?[0-9 ()\-]{5,30}$")

    @field_validator("full_name")
    @classmethod
    def _strip(cls, v: str) -> str:
        return " ".join(v.split())


class PasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=MIN_PASSWORD, max_length=200)

    @field_validator("new_password")
    @classmethod
    def _strength(cls, v: str) -> str:
        if not any(c.isalpha() for c in v) or not any(c.isdigit() for c in v):
            raise ValueError("Use letters and digits")
        return v


async def _account(uow: UnitOfWork) -> Account:
    assert uow.principal is not None
    uid = uow.principal.user_id
    async with uow.system():
        row = (await uow.execute(
            """select u.id, u.email::text as email, u.full_name, u.phone, u.actor_type::text as actor_type,
                      t.name as tenant_name, coalesce(p.trading_name, p.legal_name) as partner_name, u.created_at,
                      au.last_sign_in_at,
                      (select count(*) from auth.mfa_factors f where f.user_id = u.id and f.status = 'verified')
                        as mfa_factors,
                      (select max(l.occurred_at) from public.audit_logs l
                        where l.actor_user_id = u.id and l.action = 'user.password_changed') as password_changed_at
               from public.user_profiles u join auth.users au on au.id = u.id
               join public.tenants t on t.id = u.tenant_id
               left join public.b2b_partners p on p.id = u.partner_id
               where u.id = :u""", {"u": uid})).first()
        if row is None:
            raise NotFound("Profile not found")
        roles = (await uow.execute(
            f"""select r.name as role_name, a.scope_type::text as scope_type,
                       coalesce({SCOPE_LABEL_SQL}, 'Unknown scope') as scope_label, a.granted_at, a.expires_at,
                       coalesce((select array_agg(rp.permission_code order by rp.permission_code)
                                 from public.role_permissions rp where rp.role_id = r.id), '{{}}') as permissions
                from public.user_role_assignments a join public.roles r on r.id = a.role_id
                where a.user_id = :u and a.revoked_at is null and (a.expires_at is null or a.expires_at > now())
                order by a.scope_type, r.name""", {"u": uid})).all()
        changes = (await uow.execute(
            """select occurred_at, action, resource_type, resource_id, host(ip_address) as ip_address
               from public.audit_logs where actor_user_id = :u order by id desc limit 15""", {"u": uid})).all()
    return Account(**row._mapping, roles=[MyRole(**r._mapping) for r in roles],
                   recent_changes=[MyChange(**c._mapping) for c in changes])


@router.get("/account", response_model=Account, summary="Your profile, roles and recent changes")
async def get_account(principal: CurrentPrincipal, uow: Uow) -> Account:
    return await _account(uow)


@router.patch("", response_model=Account, summary="Update your name and phone number")
async def update_profile(body: ProfileIn, principal: CurrentPrincipal, uow: Uow) -> Account:
    async with uow.system():
        before = (await uow.execute("select full_name, phone, tenant_id from public.user_profiles where id = :u",
                                    {"u": principal.user_id})).one()
        if (before.full_name, before.phone) == (body.full_name, body.phone):
            return await _account(uow)
        await uow.execute("update public.user_profiles set full_name = :n, phone = :p where id = :u",
                          {"n": body.full_name, "p": body.phone, "u": principal.user_id})
    await audit.record(uow, action="user.profile_updated", resource_type="user", resource_id=principal.user_id,
                       tenant_id=before.tenant_id, before={"full_name": before.full_name, "phone": before.phone},
                       after=body.model_dump())
    return await _account(uow)


@router.post("/password", status_code=204, summary="Change your password (needs the current one)")
async def change_password(body: PasswordIn, principal: CurrentPrincipal, uow: Uow) -> None:
    await ratelimit.enforce("password-change", str(principal.user_id), limit=5, window_seconds=900)
    if body.new_password == body.current_password:
        raise Unprocessable("Choose a password you have not used here", extra={"code": "same_password"})
    async with uow.system():
        me = (await uow.execute("select email::text as email, full_name, tenant_id from public.user_profiles "
                                "where id = :u", {"u": principal.user_id})).one()
    if not me.email or not await verify_password(me.email, body.current_password):
        raise Unprocessable("Your current password is not correct", extra={"code": "wrong_password"})
    await set_password(principal.user_id, body.new_password)
    now = datetime.now(UTC)
    await audit.record(uow, action="user.password_changed", resource_type="user", resource_id=principal.user_id,
                       tenant_id=me.tenant_id)
    await queue_email(uow, tenant_id=me.tenant_id, template="password_changed", recipient=me.email,
                      payload={"name": me.full_name or me.email, "email": me.email,
                               "when": now.strftime("%Y-%m-%d %H:%M UTC")},
                      dedupe_key=f"password-changed:{principal.user_id}:{now.isoformat()}")
