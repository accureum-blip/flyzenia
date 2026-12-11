"""Users & roles: the platform directory, staff invitations, suspension and the role catalogue."""

import uuid

import pytest
from sqlalchemy import text

from app.core.errors import Conflict
from app.core.runtime import runtime
from app.modules.admin.users import keep_a_super_admin
from tests.integration.test_phase3_agency import key

pytestmark = pytest.mark.integration

ADMIN = "admin@flyzenia.local"  # super_admin
B2B = "b2b@flyzenia.local"  # b2b_manager: users.read/manage and roles.assign, but not every permission
OPS = "ops@flyzenia.local"  # operations_admin: no users.read
CUSTOMER = "customer@flyzenia.local"


@pytest.fixture
async def cleanup():
    yield
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("delete from auth.users where email like '%@staff-invite.example.com'"))


async def test_directory_filters_and_detail(client, as_user):
    admin = as_user(ADMIN)
    res = await client.get("/v1/admin/users", headers=admin)
    assert res.status_code == 200, res.json()
    data = res.json()
    assert data["total"] == sum(data["counts"].values()) and data["counts"]["platform_staff"] >= 4
    assert data["items"][0]["actor_type"] == "platform_staff"  # staff come first

    staff = (await client.get("/v1/admin/users", headers=admin, params={"actor_type": "platform_staff"})).json()
    assert staff["total"] == staff["counts"]["platform_staff"]
    assert all(u["actor_type"] == "platform_staff" for u in staff["items"])
    me = next(u for u in staff["items"] if u["email"] == ADMIN)
    assert [(r["role_code"], r["scope_label"]) for r in me["roles"]] == [("super_admin", "Platform")]

    found = (await client.get("/v1/admin/users", headers=admin, params={"q": "skyline"})).json()
    assert found["items"] and all("skyline" in u["email"] for u in found["items"])
    owners = (await client.get("/v1/admin/users", headers=admin, params={"role": "partner_owner"})).json()
    assert owners["items"] and all(any(r["role_code"] == "partner_owner" for r in u["roles"])
                                   for u in owners["items"])
    assert all(r["scope_label"] != "Unknown scope" for u in owners["items"] for r in u["roles"])

    ops = next(u for u in staff["items"] if u["email"] == OPS)
    detail = (await client.get(f"/v1/admin/users/{ops['id']}", headers=admin)).json()
    assert detail["can_manage"] is True and detail["history"]
    assert "super_admin" in {r["code"] for r in detail["assignable_roles"]}
    mine = (await client.get(f"/v1/admin/users/{me['id']}", headers=admin)).json()
    assert mine["can_manage"] is False  # never oneself

    # Without users.read: no directory.
    assert (await client.get("/v1/admin/users", headers=as_user(OPS))).status_code == 403
    assert (await client.get("/v1/admin/roles", headers=as_user(OPS))).status_code == 403


async def test_role_catalogue(client, as_user):
    res = await client.get("/v1/admin/roles", headers=as_user(ADMIN))
    assert res.status_code == 200
    data = res.json()
    roles = {r["code"]: r for r in data["roles"]}
    assert roles["super_admin"]["active_assignments"] >= 1
    assert len(roles["super_admin"]["permissions"]) == len(data["permissions"])
    assert roles["reporting_analyst"]["permissions"] == ["reports.read"]
    assert data["roles"][0]["scope_type"] == "platform"


async def test_invite_suspend_and_escalation_guards(client, as_user, cleanup):
    admin, b2b = as_user(ADMIN), as_user(B2B)
    email = f"agent-{uuid.uuid4().hex[:8]}@staff-invite.example.com"
    body = {"email": email, "full_name": "New Support Agent", "role_code": "support_agent"}
    res = await client.post("/v1/admin/users", headers=admin | {"Idempotency-Key": key()}, json=body)
    assert res.status_code == 201, res.json()
    user = res.json()
    assert user["actor_type"] == "platform_staff" and user["status"] == "invited"
    assert [r["role_code"] for r in user["roles"]] == ["support_agent"]
    assert user["activity"] and user["activity"][0]["action"] == "user.invited"

    res = await client.post("/v1/admin/users", headers=admin | {"Idempotency-Key": key()},
                            json=body | {"email": CUSTOMER})
    assert res.status_code == 409 and res.json()["code"] == "email_taken"
    res = await client.post("/v1/admin/users", headers=admin | {"Idempotency-Key": key()},
                            json=body | {"role_code": "partner_owner"})
    assert res.status_code == 404  # not a platform role

    # A B2B manager cannot hand out permissions they lack, nor manage someone who holds them.
    res = await client.post("/v1/admin/users", headers=b2b | {"Idempotency-Key": key()},
                            json=body | {"email": f"x-{email}", "role_code": "finance_admin"})
    assert res.status_code == 403
    res = await client.post("/v1/admin/users", headers=b2b | {"Idempotency-Key": key()},
                            json=body | {"email": f"r-{email}", "role_code": "reporting_analyst"})
    assert res.status_code == 201
    assert (await client.post(f"/v1/admin/users/{user['id']}/suspend", headers=b2b)).status_code == 403
    assert (await client.get(f"/v1/admin/users/{user['id']}", headers=b2b)).json()["can_manage"] is False

    # Suspend / reactivate.
    res = await client.post(f"/v1/admin/users/{user['id']}/suspend", headers=admin)
    assert res.status_code == 200 and res.json()["status"] == "suspended"
    suspended = (await client.get("/v1/admin/users", headers=admin, params={"status": "suspended", "q": email}))
    assert [u["id"] for u in suspended.json()["items"]] == [user["id"]]
    res = await client.post(f"/v1/admin/users/{user['id']}/reactivate", headers=admin)
    assert res.json()["status"] == "invited"
    me = (await client.get("/v1/me", headers=admin)).json()
    assert (await client.post(f"/v1/admin/users/{me['id']}/suspend", headers=admin)).status_code == 403

    # Grant and revoke a second role; both show in the history.
    res = await client.post("/v1/admin/role-assignments", headers=admin | {"Idempotency-Key": key()},
                            json={"user_id": user["id"], "role_code": "reporting_analyst", "scope_type": "platform"})
    assert res.status_code == 201, res.json()
    assert (await client.delete(f"/v1/admin/role-assignments/{res.json()['id']}", headers=admin)).status_code == 200
    detail = (await client.get(f"/v1/admin/users/{user['id']}", headers=admin)).json()
    assert [r["role_code"] for r in detail["roles"]] == ["support_agent"]
    assert any(h["role_code"] == "reporting_analyst" and h["revoked_at"] for h in detail["history"])


async def test_last_super_admin_is_kept(client, as_user, cleanup):
    admin = as_user(ADMIN)
    email = f"root-{uuid.uuid4().hex[:8]}@staff-invite.example.com"
    res = await client.post("/v1/admin/users", headers=admin | {"Idempotency-Key": key()},
                            json={"email": email, "full_name": "Second Root", "role_code": "super_admin"})
    assert res.status_code == 201
    other = res.json()
    # With another super admin around, this one may be suspended and lose the role.
    assert (await client.post(f"/v1/admin/users/{other['id']}/suspend", headers=admin)).status_code == 200
    await client.post(f"/v1/admin/users/{other['id']}/reactivate", headers=admin)
    grant = other["roles"][0]["assignment_id"]
    assert (await client.delete(f"/v1/admin/role-assignments/{grant}", headers=admin)).status_code == 200

    # Only the seeded admin remains: the guard refuses to remove them, whoever asks.
    me = (await client.get("/v1/me", headers=admin)).json()
    async with runtime().db.unit_of_work(None) as uow:
        with pytest.raises(Conflict):
            await keep_a_super_admin(uow, excluding=uuid.UUID(me["id"]))
