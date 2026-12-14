"""Agency domains are approved by the platform: the agency brands itself, asks for a domain, staff approve it (the
agency is then shown an A record to the edge's IP, a CNAME as the alternative and the TXT proof) or reject it with a
reason. Seed: "Demo Travel Brand" administered by brandadmin@demo.local; domain checks run in mock mode (.test names
count as correctly configured)."""

import io
import uuid

import PIL.Image
import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.core.runtime import runtime

pytestmark = pytest.mark.integration
DEMO = "00000000-0000-0000-0000-0000000000b1"
BRAND_ADMIN = "brandadmin@demo.local"
B2B = "b2b@flyzenia.local"


def png() -> bytes:
    buf = io.BytesIO()
    PIL.Image.new("RGB", (200, 60), (15, 118, 110)).save(buf, "PNG")
    return buf.getvalue()


async def emails(template: str, domain: str) -> list[dict]:
    async with runtime().db.engine.connect() as conn:
        rows = (await conn.execute(text(
            "select payload from public.notifications_outbox where template = :t and payload->>'domain' = :d"),
            {"t": template, "d": domain})).all()
    return [r.payload for r in rows]


@pytest.fixture
async def demo_clean(client, as_user):
    async def reset():
        async with runtime().db.engine.begin() as conn:
            await conn.execute(text("delete from public.tenant_domains where tenant_id = :t and kind = 'custom'"),
                               {"t": DEMO})
        await client.delete(f"/v1/tenants/{DEMO}/branding/logo", headers=as_user(BRAND_ADMIN))
    await reset()
    settings = get_settings()
    before, settings.edge_ip = settings.edge_ip, "203.0.113.10"
    yield
    settings.edge_ip = before
    await reset()


async def test_agency_requests_domain_and_platform_approves_or_rejects(client, as_user, demo_clean):
    admin, staff = as_user(BRAND_ADMIN), as_user(B2B)
    run = uuid.uuid4().hex[:6]
    good, bad = f"book-{run}.demo.test", f"cheap-{run}.demo.test"

    # Brand first: no logo, no domain request.
    res = await client.post(f"/v1/tenants/{DEMO}/domains", headers=admin, json={"domain": good})
    assert res.status_code == 409 and res.json()["code"] == "branding_incomplete"
    res = await client.post(f"/v1/tenants/{DEMO}/branding/logo", headers=admin,
                            files={"file": ("logo.png", png(), "image/png")})
    assert res.status_code == 200, res.json()

    # The request waits for approval and shows no DNS records yet.
    res = await client.post(f"/v1/tenants/{DEMO}/domains", headers=admin, json={"domain": good})
    assert res.status_code == 201, res.json()
    d1 = res.json()
    assert d1["status"] == "requested" and d1["dns_records"] == []
    res = await client.post(f"/v1/tenants/{DEMO}/domains/{d1['id']}/verify", headers=admin)
    assert res.status_code == 409 and res.json()["code"] == "domain_not_approved"
    assert (await client.get("/v1/edge/tls-allowed", params={"domain": good})).status_code == 404
    d2 = (await client.post(f"/v1/tenants/{DEMO}/domains", headers=admin, json={"domain": bad})).json()

    # Only platform staff review; they see the agency's brand beside the request.
    assert (await client.get("/v1/admin/domain-requests", headers=admin)).status_code == 403
    res = await client.post(f"/v1/admin/domain-requests/{d1['id']}/approve", headers=admin, json={})
    assert res.status_code == 403
    queue = (await client.get("/v1/admin/domain-requests", headers=staff)).json()
    mine = {q["domain"]: q for q in queue if q["tenant_id"] == DEMO}
    assert set(mine) == {good, bad}
    assert mine[good]["display_name"] and mine[good]["logo_url"] and mine[good]["requested_by"] == BRAND_ADMIN

    # Approve: the agency gets the A record to the edge IP, the CNAME as the alternative, and the TXT proof.
    res = await client.post(f"/v1/admin/domain-requests/{d1['id']}/approve", headers=staff, json={})
    assert res.status_code == 200, res.json()
    assert res.json()["status"] == "pending"
    res = await client.post(f"/v1/admin/domain-requests/{d1['id']}/approve", headers=staff, json={})
    assert res.status_code == 409 and res.json()["code"] == "already_reviewed"
    [d1] = [d for d in (await client.get(f"/v1/tenants/{DEMO}/domains", headers=admin)).json() if d["domain"] == good]
    records = {(r["type"], r["value"], r["alternative"]) for r in d1["dns_records"]}
    assert ("A", "203.0.113.10", False) in records
    assert ("CNAME", get_settings().edge_hostname, True) in records
    assert any(r["type"] == "TXT" and r["name"] == f"_flyzenia-verify.{good}" for r in d1["dns_records"])
    [mail] = await emails("domain_approved", good)
    assert "203.0.113.10" in mail["records"] and "_flyzenia-verify" in mail["records"]
    res = await client.post(f"/v1/tenants/{DEMO}/domains/{d1['id']}/verify", headers=admin)
    assert res.json()["status"] == "verified"
    assert (await client.get("/v1/tenants/resolve", params={"host": good})).json()["id"] == DEMO

    # Reject: a reason is required and shown to the agency, who may ask again.
    res = await client.post(f"/v1/admin/domain-requests/{d2['id']}/reject", headers=staff, json={"note": ""})
    assert res.status_code == 422 and res.json()["code"] == "reason_required"
    reason = "The name suggests a different company. Use a domain you own."
    res = await client.post(f"/v1/admin/domain-requests/{d2['id']}/reject", headers=staff, json={"note": reason})
    assert res.status_code == 200 and res.json()["status"] == "rejected"
    [d2] = [d for d in (await client.get(f"/v1/tenants/{DEMO}/domains", headers=admin)).json() if d["domain"] == bad]
    assert d2["review_note"] == reason and d2["dns_records"] == []
    assert (await emails("domain_rejected", bad))[0]["reason"] == reason
    res = await client.post(f"/v1/tenants/{DEMO}/domains", headers=admin, json={"domain": bad})
    assert res.status_code == 201 and res.json()["status"] == "requested"

    # Staff adding a domain for a brand approve it at once (within the plan's two custom domains).
    res = await client.delete(f"/v1/tenants/{DEMO}/domains/{res.json()['id']}", headers=admin)
    assert res.status_code == 200
    res = await client.post(f"/v1/tenants/{DEMO}/domains", headers=staff, json={"domain": f"staff-{run}.demo.test"})
    assert res.status_code == 201 and res.json()["status"] == "pending" and res.json()["dns_records"]
