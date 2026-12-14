"""Each website has its CRM under /crm on the same address: the platform's on the main website, an agency's on its
own. The CRM asks which brand an address belongs to (also before the brand is live), and brand invitations link to
the brand's own CRM."""

import uuid

import pytest

from app.core.runtime import runtime
from app.modules.whitelabel import brands
from tests.integration.test_phase3_agency import key
from tests.integration.test_phase8_white_label import new_brand

pytestmark = pytest.mark.integration
DEMO = "00000000-0000-0000-0000-0000000000b1"
PLATFORM = "00000000-0000-0000-0000-000000000001"


async def test_crm_address_belongs_to_one_brand(client, as_user):
    res = await client.get("/v1/tenants/resolve-crm", params={"host": "demo.localhost:3000"})
    assert res.status_code == 200 and res.json()["id"] == DEMO and res.json()["kind"] == "white_label"
    assert (await client.get("/v1/tenants/resolve-crm", params={"host": "localhost"})).json()["id"] == PLATFORM
    assert (await client.get("/v1/tenants/resolve-crm", params={"host": "nobody.example"})).status_code == 404

    # A brand that is not live yet still has its CRM (to set up before launch); its website does not answer.
    brand = await new_brand(client, as_user)
    host = f"{brand['code']}.localhost"
    assert brand["status"] == "pending"
    assert brand["crm_url"].startswith(f"http://{host}") and brand["crm_url"].endswith("/crm")
    assert (await client.get("/v1/tenants/resolve-crm", params={"host": host})).json()["id"] == brand["id"]
    assert (await client.get("/v1/tenants/resolve", params={"host": host})).status_code == 404


async def test_brand_invitation_links_to_the_brand_crm(client, as_user):
    brand = await new_brand(client, as_user)
    res = await client.post(f"/v1/tenants/{brand['id']}/users",
                            headers=as_user("b2b@flyzenia.local") | {"Idempotency-Key": key()},
                            json={"email": f"staff-{uuid.uuid4().hex[:8]}@sunny.test", "full_name": "Sunny Staff",
                                  "role_code": "tenant_staff"})
    assert res.status_code == 201, res.json()
    # Invitation emails link to <crm>/auth/accept: the brand's own CRM, or the platform's for the platform.
    async with runtime().db.unit_of_work(None) as uow:
        assert await brands.tenant_crm_url(uow, brand["id"]) == brand["crm_url"]
        assert await brands.tenant_crm_url(uow, PLATFORM) == "http://localhost:3000/crm"
        assert await brands.tenant_crm_url(uow, DEMO) == "http://demo.localhost:3000/crm"
