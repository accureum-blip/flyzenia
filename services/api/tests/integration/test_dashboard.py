"""The operations dashboard: panels follow the caller's platform permissions."""

import pytest

pytestmark = pytest.mark.integration

ADMIN = "admin@flyzenia.local"  # every panel
OPS = "ops@flyzenia.local"  # bookings, support, providers, payments; not partners
MARKETING = "marketing@flyzenia.local"  # none of the panels
OWNER = "owner@skyline.local"


async def test_admin_sees_every_panel(client, as_user):
    res = await client.get("/v1/admin/dashboard", headers=as_user(ADMIN))
    assert res.status_code == 200, res.json()
    d = res.json()
    b = d["bookings"]
    assert len(b["daily"]) == 30 and b["daily"][-1]["day"] > b["daily"][0]["day"]
    assert sum(p["created"] for p in b["daily"]) >= b["today"]["created"]
    assert b["last_30_days"]["created"] >= b["last_7_days"]["created"] >= b["today"]["created"]
    assert sum(c["created"] for c in b["by_channel"]) == b["last_30_days"]["created"]
    assert len(b["recent"]) <= 8 and all(r["reference"] for r in b["recent"])
    assert set(b["attention"]) == {"supplier_failed", "payment_failed", "pending_approval", "refunds_due"}
    assert d["support"]["open"] >= d["support"]["overdue"]
    assert d["partners"]["active"] >= 1
    assert any(p["name"] for p in d["providers"])
    assert d["finance"]["open_disputes"] >= 0


async def test_panels_follow_permissions(client, as_user):
    ops = (await client.get("/v1/admin/dashboard", headers=as_user(OPS))).json()
    assert ops["bookings"] and ops["support"] and ops["providers"] is not None and ops["finance"]
    assert ops["partners"] is None
    assert (await client.get("/v1/admin/dashboard", headers=as_user(MARKETING))).status_code == 403
    assert (await client.get("/v1/admin/dashboard", headers=as_user(OWNER))).status_code == 403
