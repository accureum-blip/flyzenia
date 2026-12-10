import uuid

import pytest

pytestmark = pytest.mark.integration

ADMIN = "admin@flyzenia.local"
OPS = "ops@flyzenia.local"
CUSTOMER = "customer@flyzenia.local"
BRAND_ADMIN = "brandadmin@demo.local"
SHOPPER = "shopper@demo.local"
DEMO_TENANT = "00000000-0000-0000-0000-0000000000b1"
PLATFORM_TENANT = "00000000-0000-0000-0000-000000000001"
SHOPPER_ID = "10000000-0000-0000-0000-000000000005"
CUSTOMER_ID = "10000000-0000-0000-0000-000000000003"


def _key() -> str:
    return f"test-{uuid.uuid4()}"


async def test_health(client):
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    ready = await client.get("/readyz")
    assert ready.status_code == 200, ready.json()


async def test_me_requires_auth(client):
    res = await client.get("/v1/me")
    assert res.status_code == 401
    assert res.json()["code"] == "unauthenticated"


async def test_tampered_token_rejected(client, sign_in):
    token = sign_in(CUSTOMER)
    head, payload, sig = token.split(".")
    res = await client.get("/v1/me", headers={"Authorization": f"Bearer {head}.{payload}.{sig[::-1]}"})
    assert res.status_code == 401


async def test_me_for_brand_shopper(client, as_user):
    res = await client.get("/v1/me", headers=as_user(SHOPPER))
    assert res.status_code == 200
    me = res.json()
    assert me["tenant_code"] == "demo-brand"
    assert me["actor_type"] == "customer"
    assert me["permissions"] == []


async def test_me_for_super_admin(client, as_user):
    me = (await client.get("/v1/me", headers=as_user(ADMIN))).json()
    grants = {(p["permission_code"], p["scope_type"]) for p in me["permissions"]}
    assert ("audit.read", "platform") in grants and ("roles.assign", "platform") in grants


async def test_resolve_tenant_by_host(client):
    res = await client.get("/v1/tenants/resolve", params={"host": "Demo.Localhost:3000"})
    assert res.status_code == 200 and res.json()["code"] == "demo-brand"
    assert (await client.get("/v1/tenants/resolve", params={"host": "unknown.example"})).status_code == 404


async def test_customer_cannot_read_audit_logs(client, as_user):
    res = await client.get("/v1/admin/audit-logs", headers=as_user(CUSTOMER))
    assert res.status_code == 403


async def test_role_assignment_is_idempotent_audited_and_revocable(client, as_user):
    body = {"user_id": SHOPPER_ID, "role_code": "tenant_admin", "scope_type": "tenant", "scope_id": DEMO_TENANT}
    key = _key()
    first = await client.post("/v1/admin/role-assignments", json=body,
                              headers=as_user(BRAND_ADMIN, **{"Idempotency-Key": key}))
    assert first.status_code == 201, first.json()
    assignment_id = first.json()["id"]
    try:
        replay = await client.post("/v1/admin/role-assignments", json=body,
                                   headers=as_user(BRAND_ADMIN, **{"Idempotency-Key": key}))
        assert replay.status_code == 201
        assert replay.json() == first.json()
        assert replay.headers.get("idempotent-replayed") == "true"

        reused = await client.post("/v1/admin/role-assignments", json={**body, "role_code": "travel_agent"},
                                   headers=as_user(BRAND_ADMIN, **{"Idempotency-Key": key}))
        assert reused.status_code == 422 and reused.json()["code"] == "idempotency_key_reused"

        dup = await client.post("/v1/admin/role-assignments", json=body,
                                headers=as_user(BRAND_ADMIN, **{"Idempotency-Key": _key()}))
        assert dup.status_code == 409

        logs = (await client.get("/v1/admin/audit-logs", params={"resource_id": SHOPPER_ID},
                                 headers=as_user(BRAND_ADMIN))).json()
        assert any(e["action"] == "role.assigned" and e["after_data"]["id"] == assignment_id for e in logs)
    finally:
        revoked = await client.delete(f"/v1/admin/role-assignments/{assignment_id}", headers=as_user(BRAND_ADMIN))
        assert revoked.status_code == 200


async def test_brand_admin_cannot_act_outside_own_tenant(client, as_user):
    other_tenant = {"user_id": CUSTOMER_ID, "role_code": "tenant_admin",
                    "scope_type": "tenant", "scope_id": PLATFORM_TENANT}
    res = await client.post("/v1/admin/role-assignments", json=other_tenant,
                            headers=as_user(BRAND_ADMIN, **{"Idempotency-Key": _key()}))
    assert res.status_code == 403

    escalate = {"user_id": SHOPPER_ID, "role_code": "super_admin", "scope_type": "platform"}
    res = await client.post("/v1/admin/role-assignments", json=escalate,
                            headers=as_user(BRAND_ADMIN, **{"Idempotency-Key": _key()}))
    assert res.status_code == 403


async def test_brand_admin_audit_view_excludes_other_tenants(client, as_user):
    logs = (await client.get("/v1/admin/audit-logs", headers=as_user(BRAND_ADMIN))).json()
    assert all(e["tenant_id"] == DEMO_TENANT for e in logs)


async def test_ops_admin_cannot_grant_roles(client, as_user):
    body = {"user_id": SHOPPER_ID, "role_code": "tenant_admin", "scope_type": "tenant", "scope_id": DEMO_TENANT}
    res = await client.post("/v1/admin/role-assignments", json=body,
                            headers=as_user(OPS, **{"Idempotency-Key": _key()}))
    assert res.status_code == 403


async def test_missing_idempotency_key(client, as_user):
    body = {"user_id": SHOPPER_ID, "role_code": "tenant_admin", "scope_type": "tenant", "scope_id": DEMO_TENANT}
    res = await client.post("/v1/admin/role-assignments", json=body, headers=as_user(BRAND_ADMIN))
    assert res.status_code == 422  # header is declared required on the route
