"""Website themes: the platform curates a library (24 built-in themes: five homepage layouts in several styles, plus
copies it makes), picks which themes each agency may use at onboarding or later, and the agency switches between
them in My brand > Theme. Seed: "Demo Travel Brand" (demo.localhost) administered by brandadmin@demo.local."""

import uuid

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from tests.integration.test_phase3_agency import key
from tests.integration.test_phase8_white_label import BRANDING

pytestmark = pytest.mark.integration
DEMO = "00000000-0000-0000-0000-0000000000b1"
BRAND_ADMIN = "brandadmin@demo.local"
B2B = "b2b@flyzenia.local"
LAYOUTS = {"horizon", "split", "spotlight", "minimal", "magazine"}


async def library(client, as_user) -> dict[str, dict]:
    res = await client.get("/v1/admin/themes", headers=as_user(B2B))
    assert res.status_code == 200, res.json()
    return {t["code"]: t for t in res.json()}


async def test_library_and_copies(client, as_user):
    staff, admin = as_user(B2B), as_user(BRAND_ADMIN)
    themes = await library(client, as_user)
    builtin = [t for t in themes.values() if t["builtin"]]
    assert len(builtin) == 24 and {t["layout"] for t in builtin} == LAYOUTS
    assert themes["horizon-classic"]["agencies_using"] >= 1
    assert (await client.get("/v1/admin/themes", headers=admin)).status_code == 403

    # Copy a theme with other colours and fonts: same layout, new style.
    code = f"sunset-{uuid.uuid4().hex[:6]}"
    src = themes["horizon-sunset"]
    body = {"from_theme_id": src["id"], "code": code, "name": "Sunset Gold",
            "style": {"primary": "#7c2d12", "font": "serif"}, "grant_all": True}
    assert (await client.post("/v1/admin/themes", headers=admin, json=body)).status_code == 403
    res = await client.post("/v1/admin/themes", headers=staff, json=body)
    assert res.status_code == 201, res.json()
    copy = res.json()
    try:
        assert copy["layout"] == "horizon" and copy["based_on"] == src["id"] and not copy["builtin"]
        assert copy["style"] == src["style"] | {"primary": "#7c2d12", "font": "serif"}
        assert copy["agencies_allowed"] == src["agencies_allowed"]
        assert (await client.post("/v1/admin/themes", headers=staff, json=body)).json()["code"] == "theme_exists"

        # Built-in styles are fixed; copies can be restyled; any theme can be renamed or retired.
        res = await client.patch(f"/v1/admin/themes/{src['id']}", headers=staff, json={"style": {"font": "sans"}})
        assert res.status_code == 422 and res.json()["code"] == "builtin_style"
        res = await client.patch(f"/v1/admin/themes/{copy['id']}", headers=staff,
                                 json={"name": "Sunset Copper", "style": {"radius": "sharp"}})
        assert res.json()["name"] == "Sunset Copper" and res.json()["style"]["radius"] == "sharp"

        # A retired theme is no longer offered to agencies.
        offered = (await client.get(f"/v1/tenants/{DEMO}/themes", headers=admin)).json()
        assert code in {t["code"] for t in offered["available"]}
        res = await client.patch(f"/v1/admin/themes/{copy['id']}", headers=staff, json={"status": "retired"})
        assert res.json()["status"] == "retired"
        offered = (await client.get(f"/v1/tenants/{DEMO}/themes", headers=admin)).json()
        assert code not in {t["code"] for t in offered["available"]}
        res = await client.put(f"/v1/tenants/{DEMO}/theme", headers=admin, json={"theme_id": copy["id"]})
        assert res.status_code == 422 and res.json()["code"] == "theme_retired"
    finally:
        async with runtime().db.engine.begin() as conn:
            await conn.execute(text("delete from public.storefront_themes where id = :id"), {"id": copy["id"]})


async def test_onboarding_picks_themes_and_agency_switches(client, as_user):
    staff = as_user(B2B)
    themes = await library(client, as_user)
    picked = [themes[c]["id"] for c in ("split-coast", "minimal-mono", "magazine-voyage")]
    code = f"t{uuid.uuid4().hex[:8]}"
    res = await client.post("/v1/admin/tenants", headers=staff | {"Idempotency-Key": key()}, json={
        "code": code, "name": f"Theme {code}", "legal_name": f"Theme {code} Ltd", "contact_email": f"{code}@th.test",
        "default_currency": "GBP", "plan_code": "starter", "trial_days": 0,
        "admin_email": f"admin-{code}@th.test", "admin_name": "Tia Theme", "theme_ids": picked})
    assert res.status_code == 201, res.json()
    tid = res.json()["id"]

    # Only the picked themes; the website starts on the first of them.
    access = (await client.get(f"/v1/admin/tenants/{tid}/themes", headers=staff)).json()
    assert set(access["theme_ids"]) == set(picked) and access["current_theme_id"] == picked[0]

    # Staff cannot take away the theme the agency uses, but can change the rest.
    res = await client.put(f"/v1/admin/tenants/{tid}/themes", headers=staff, json={"theme_ids": picked[1:]})
    assert res.status_code == 409 and res.json()["code"] == "theme_in_use"
    res = await client.put(f"/v1/admin/tenants/{tid}/themes", headers=staff,
                           json={"theme_ids": [picked[0], themes["spotlight-ruby"]["id"]]})
    assert res.status_code == 200 and len(res.json()["theme_ids"]) == 2

    # Leaving the list out at onboarding allows every active theme.
    code2 = f"t{uuid.uuid4().hex[:8]}"
    res = await client.post("/v1/admin/tenants", headers=staff | {"Idempotency-Key": key()}, json={
        "code": code2, "name": f"Theme {code2}", "legal_name": f"Theme {code2} Ltd",
        "contact_email": f"{code2}@th.test", "default_currency": "GBP", "plan_code": "starter", "trial_days": 0,
        "admin_email": f"admin-{code2}@th.test", "admin_name": "Tia Theme"})
    access = (await client.get(f"/v1/admin/tenants/{res.json()['id']}/themes", headers=staff)).json()
    active = [t for t in themes.values() if t["status"] == "active"]
    assert len(access["theme_ids"]) == len(active)
    assert access["current_theme_id"] == themes["horizon-classic"]["id"]


async def test_agency_switches_theme_and_previews(client, as_user):
    staff, admin = as_user(B2B), as_user(BRAND_ADMIN)
    themes = await library(client, as_user)
    classic, mono = themes["horizon-classic"], themes["minimal-mono"]
    original = (await client.get(f"/v1/admin/tenants/{DEMO}/themes", headers=staff)).json()
    try:
        site = (await client.get("/v1/tenants/resolve", params={"host": "demo.localhost"})).json()
        colours = (site["branding"]["primary_color"], site["branding"]["accent_color"])

        # Preview another allowed theme before switching; unknown or disallowed themes are ignored.
        res = await client.get("/v1/tenants/resolve", params={"host": "demo.localhost", "preview_theme": mono["code"]})
        assert res.json()["theme"]["layout"] == "minimal" and res.json()["previewing"] is True
        res = await client.put(f"/v1/admin/tenants/{DEMO}/themes", headers=staff,
                               json={"theme_ids": [original["current_theme_id"]]})
        assert res.status_code == 200
        res = await client.get("/v1/tenants/resolve", params={"host": "demo.localhost", "preview_theme": mono["code"]})
        assert res.json()["previewing"] is False

        # Only allowed themes can be chosen.
        res = await client.put(f"/v1/tenants/{DEMO}/theme", headers=admin, json={"theme_id": mono["id"]})
        assert res.status_code == 422 and res.json()["code"] == "theme_not_allowed"
        await client.put(f"/v1/admin/tenants/{DEMO}/themes", headers=staff, json={"theme_ids": original["theme_ids"]})

        # Switching keeps the brand's colours unless asked to use the theme's.
        res = await client.put(f"/v1/tenants/{DEMO}/theme", headers=admin, json={"theme_id": mono["id"]})
        assert res.status_code == 200 and res.json()["current"]["code"] == mono["code"]
        site = (await client.get("/v1/tenants/resolve", params={"host": "demo.localhost"})).json()
        assert site["theme"] == {"code": mono["code"], "name": mono["name"], "layout": "minimal",
                                 "style": mono["style"]} and site["previewing"] is False
        assert (site["branding"]["primary_color"], site["branding"]["accent_color"]) == colours
        res = await client.put(f"/v1/tenants/{DEMO}/theme", headers=admin,
                               json={"theme_id": classic["id"], "use_theme_colours": True})
        site = (await client.get("/v1/tenants/resolve", params={"host": "demo.localhost"})).json()
        assert site["branding"]["primary_color"] == classic["style"]["primary"]
        assert (await client.get(f"/v1/admin/tenants/{DEMO}/themes", headers=admin)).status_code == 403
    finally:
        await client.put(f"/v1/admin/tenants/{DEMO}/themes", headers=staff, json={"theme_ids": original["theme_ids"]})
        await client.put(f"/v1/tenants/{DEMO}/theme", headers=admin, json={"theme_id": original["current_theme_id"]})
        await client.put(f"/v1/tenants/{DEMO}/branding", headers=admin, json=BRANDING)
