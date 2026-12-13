"""Agency access (docs/AGENCY_CRM.md, part A): the master CRM sets each brand's products and suppliers."""

import pytest

from tests.integration.test_phase8_white_label import B2B, BRAND_ADMIN, DEMO, new_brand

pytestmark = pytest.mark.integration


def settings_body(products, currency="GBP"):
    return {"default_currency": currency, "currencies": [currency], "products": products, "customer_signup": True}


async def test_brand_sells_only_the_products_the_platform_allows(client, as_user):
    brand = await new_brand(client, as_user)
    tid, staff = brand["id"], as_user(B2B)
    assert brand["settings"]["allowed_products"] == ["flights"] and brand["settings"]["products"] == ["flights"]

    res = await client.put(f"/v1/tenants/{tid}/settings", headers=staff, json=settings_body(["flights", "hotels"]))
    assert res.status_code == 422 and res.json()["code"] == "product_not_allowed"

    res = await client.put(f"/v1/admin/tenants/{tid}/allowed-products", headers=staff,
                           json={"allowed_products": ["flights", "hotels", "cars", "cruises"]})
    assert res.status_code == 200, res.json()
    assert res.json()["allowed_products"] == ["flights", "hotels", "cars", "cruises"]
    assert res.json()["products"] == ["flights"]                    # allowing does not switch anything on
    res = await client.put(f"/v1/tenants/{tid}/settings", headers=staff, json=settings_body(["flights", "cars"]))
    assert res.status_code == 200 and res.json()["products"] == ["flights", "cars"]

    # Taking a product away also takes it off the storefront; something always stays on sale.
    res = await client.put(f"/v1/admin/tenants/{tid}/allowed-products", headers=staff,
                           json={"allowed_products": ["flights"]})
    assert res.json()["products"] == ["flights"]
    res = await client.put(f"/v1/admin/tenants/{tid}/allowed-products", headers=staff,
                           json={"allowed_products": ["hotels"]})
    assert res.json()["products"] == ["hotels"]
    detail = (await client.get(f"/v1/tenants/{tid}", headers=staff)).json()
    assert detail["settings"]["allowed_products"] == ["hotels"]

    res = await client.put(f"/v1/admin/tenants/{tid}/allowed-products", headers=staff,
                           json={"allowed_products": ["boats"]})
    assert res.status_code == 422
    res = await client.put(f"/v1/admin/tenants/{tid}/allowed-products", headers=staff, json={"allowed_products": []})
    assert res.status_code == 422


async def test_platform_blocks_and_allows_suppliers_per_brand(client, as_user):
    brand = await new_brand(client, as_user)
    tid, staff = brand["id"], as_user(B2B)

    rows = (await client.get(f"/v1/admin/tenants/{tid}/suppliers", headers=staff)).json()
    mock = next(r for r in rows if r["code"] == "mock")
    assert mock["allowed"] and mock["brand_enabled"]
    assert "mock" in {r["code"] for r in (await client.get(f"/v1/tenants/{tid}/suppliers", headers=staff)).json()}

    # The brand re-prioritises it; a platform block hides it from the brand and overrides that choice.
    url = f"/v1/tenants/{tid}/suppliers/{mock['provider_id']}"
    assert (await client.put(url, headers=staff, json={"enabled": True, "priority": 4})).status_code == 200
    res = await client.put(f"/v1/admin/tenants/{tid}/suppliers/{mock['provider_id']}", headers=staff,
                           json={"allowed": False})
    assert res.status_code == 200 and not res.json()["allowed"]
    assert "mock" not in {r["code"] for r in (await client.get(f"/v1/tenants/{tid}/suppliers", headers=staff)).json()}
    assert (await client.put(url, headers=staff, json={"enabled": True})).status_code == 404

    res = await client.put(f"/v1/admin/tenants/{tid}/suppliers/{mock['provider_id']}", headers=staff,
                           json={"allowed": True})
    assert res.json()["allowed"] and res.json()["brand_enabled"]
    brand_rows = (await client.get(f"/v1/tenants/{tid}/suppliers", headers=staff)).json()
    assert next(r for r in brand_rows if r["code"] == "mock")["enabled"]

    # Suppliers for products the brand may not sell are not offered to it.
    await client.put(f"/v1/admin/tenants/{tid}/allowed-products", headers=staff, json={"allowed_products": ["hotels"]})
    assert "mock" not in {r["code"] for r in (await client.get(f"/v1/tenants/{tid}/suppliers", headers=staff)).json()}


async def test_brand_users_cannot_change_their_own_access(client, as_user):
    h = as_user(BRAND_ADMIN)
    assert (await client.get(f"/v1/admin/tenants/{DEMO}/suppliers", headers=h)).status_code == 403
    res = await client.put(f"/v1/admin/tenants/{DEMO}/allowed-products", headers=h,
                           json={"allowed_products": ["flights", "hotels"]})
    assert res.status_code == 403
    own = (await client.get(f"/v1/tenants/{DEMO}", headers=h)).json()
    assert own["settings"]["allowed_products"] == ["flights"]
