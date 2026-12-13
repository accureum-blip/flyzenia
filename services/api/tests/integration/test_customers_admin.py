"""Internal customer management: visibility follows RLS, edits need customers.manage."""

import pytest

pytestmark = pytest.mark.integration

ADMIN = "admin@flyzenia.local"
BRAND_ADMIN = "brandadmin@demo.local"
CUSTOMER = "customer@flyzenia.local"
DEMO_TENANT = "00000000-0000-0000-0000-0000000000b1"


async def test_staff_list_search_and_detail(client, as_user):
    admin = as_user(ADMIN)
    res = await client.get("/v1/admin/customers", headers=admin)
    assert res.status_code == 200, res.json()
    data = res.json()
    assert data["total"] >= 1 and data["items"]
    assert {i["source"] for i in data["items"]} <= {"self_service", "partner"}

    partner = (await client.get("/v1/admin/customers?source=partner", headers=admin)).json()
    assert all(i["partner_id"] for i in partner["items"])

    some = data["items"][0]
    found = (await client.get("/v1/admin/customers", headers=admin, params={"q": some["full_name"][:4]})).json()
    assert any(i["id"] == some["id"] for i in found["items"])

    detail = (await client.get(f"/v1/admin/customers/{some['id']}", headers=admin)).json()
    assert detail["id"] == some["id"] and detail["can_manage"] is True
    assert len(detail["bookings"]) == detail["booking_count"] or detail["booking_count"] > 200
    for t in detail["travellers"]:
        assert t["document_number_masked"] is None or t["document_number_masked"].startswith("••••")


async def test_staff_edit_and_status(client, as_user):
    admin = as_user(ADMIN)
    items = (await client.get("/v1/admin/customers", headers=admin)).json()["items"]
    target = next(i for i in items if i["status"] == "active")
    url = f"/v1/admin/customers/{target['id']}"
    res = await client.patch(url, headers=admin, json={"notes": "VIP - prefers aisle seats", "status": "suspended"})
    assert res.status_code == 200, res.json()
    assert res.json()["notes"] == "VIP - prefers aisle seats" and res.json()["status"] == "suspended"
    res = await client.patch(url, headers=admin, json={"status": "active", "notes": None})
    assert res.json()["status"] == "active" and res.json()["notes"] is None
    logs = (await client.get("/v1/admin/audit-logs?resource_type=customer", headers=admin)).json()
    assert any(e["action"] == "customer.updated" for e in logs)

    with_login = next((i for i in items if i["has_login"]), None)
    if with_login:
        res = await client.patch(f"/v1/admin/customers/{with_login['id']}", headers=admin,
                                 json={"email": "changed@example.com"})
        assert res.status_code == 422


async def test_brand_admin_sees_and_edits_own_tenant_only(client, as_user):
    brand = as_user(BRAND_ADMIN)
    res = await client.get("/v1/admin/customers", headers=brand)
    assert res.status_code == 200
    items = res.json()["items"]
    assert all(i["tenant_id"] == DEMO_TENANT for i in items)
    if items:
        # Agency staff keep their own customer list (Agency CRM part C).
        detail = (await client.get(f"/v1/admin/customers/{items[0]['id']}", headers=brand)).json()
        assert detail["can_manage"] is True
        res = await client.patch(f"/v1/admin/customers/{items[0]['id']}", headers=brand, json={"notes": "x"})
        assert res.status_code == 200 and res.json()["notes"] == "x"

    admin_items = (await client.get("/v1/admin/customers?limit=200", headers=as_user(ADMIN))).json()["items"]
    other = next((i for i in admin_items if i["tenant_id"] != DEMO_TENANT), None)
    if other:
        assert (await client.get(f"/v1/admin/customers/{other['id']}", headers=brand)).status_code == 404
        res = await client.patch(f"/v1/admin/customers/{other['id']}", headers=brand, json={"notes": "x"})
        assert res.status_code == 404


async def test_shoppers_cannot_list_customers(client, as_user):
    assert (await client.get("/v1/admin/customers", headers=as_user(CUSTOMER))).status_code == 403
