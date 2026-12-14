"""Agencies a distributor creates brand themselves when the distributor allows it: their customers' documents and
emails carry the agency's name, logo and contact details; otherwise the nearest brand above them, or the platform's.

Seed network: Atlas Wholesale (root) -> Harbour Travel (sub-reseller) -> Meridian Travel (sub-agent)."""

import io
import uuid

import PIL.Image
import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from tests.integration.test_phase3_agency import key
from tests.integration.test_phase6_resellers import (
    ATLAS_OWNER,
    HARBOUR,
    HARBOUR_OWNER,
    MERIDIAN,
    MERIDIAN_AGENT,
    meridian_booking,
    network,
)

pytestmark = pytest.mark.integration
HARBOUR_BRAND = {"display_name": "Harbour Holidays", "primary_color": "#1D4ED8",
                 "support_email": "hello@harbour.example", "support_phone": "+44 20 7000 0000",
                 "footer_text": "Harbour Travel Ltd · 1 Quay Street · Bristol"}


def png() -> bytes:
    buf = io.BytesIO()
    PIL.Image.new("RGB", (200, 60), (29, 78, 216)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
async def clean_branding():
    async def reset():
        async with runtime().db.engine.begin() as conn:
            await conn.execute(text("delete from public.b2b_partner_branding where partner_id in (:h, :m)"),
                               {"h": HARBOUR, "m": MERIDIAN})
            await conn.execute(text("update public.b2b_partner_relationships set allow_own_branding = false "
                                    "where child_partner_id in (:h, :m)"), {"h": HARBOUR, "m": MERIDIAN})
    await reset()
    yield
    await reset()


async def allow(client, headers, child: str, allowed: bool) -> dict:
    res = await client.patch(f"/v1/reseller/downstream/{child}", headers=headers, json={"allow_branding": allowed})
    assert res.status_code == 200, res.json()
    return next(d for d in res.json()["downstream"] if d["partner_id"] == child)


async def test_distributor_allows_branding_and_documents_follow(client, as_user, clean_branding):
    atlas, harbour = as_user(ATLAS_OWNER), as_user(HARBOUR_OWNER)

    # Not allowed yet: the agency sees why, and cannot set a brand.
    mine = (await client.get("/v1/partner/branding", headers=harbour)).json()
    assert mine["allowed"] is False and mine["shown"]["source"] == "platform" and mine["can_manage"]
    res = await client.put("/v1/partner/branding", headers=harbour, json=HARBOUR_BRAND)
    assert res.status_code == 403 and res.json()["code"] == "branding_not_allowed"

    # The distributor ticks it; the account reference is left alone.
    before = next(d for d in (await network(client, atlas))["downstream"] if d["partner_id"] == HARBOUR)
    row = await allow(client, atlas, HARBOUR, True)
    assert row["allow_branding"] is True and row["account_reference"] == before["account_reference"]
    res = await client.put("/v1/partner/branding", headers=harbour, json=HARBOUR_BRAND)
    assert res.status_code == 200, res.json()
    assert res.json()["primary_color"] == "#1d4ed8" and res.json()["shown"] == {
        "source": "own", "name": "Harbour Holidays", "logo_url": None, "primary_color": "#1d4ed8"}
    res = await client.post("/v1/partner/branding/logo", headers=harbour,
                            files={"file": ("logo.png", png(), "image/png")})
    assert res.status_code == 200 and res.json()["logo_url"].endswith(".png")

    # Meridian (below Harbour, not allowed itself) sells under Harbour's brand.
    meridian_view = (await client.get("/v1/partner/branding", headers=as_user(MERIDIAN_AGENT))).json()
    assert meridian_view["shown"]["source"] == "upstream" and meridian_view["shown"]["name"] == "Harbour Holidays"
    assert meridian_view["can_manage"] is False
    _, booking = await meridian_booking(client, as_user, ref=f"BR-{uuid.uuid4().hex[:6]}")
    agent = as_user(MERIDIAN_AGENT)
    pdf = await client.get(f"/v1/bookings/{booking['id']}/documents/itinerary", headers=agent)
    assert pdf.status_code == 200 and b"Harbour Holidays" in pdf.content and b"/Subtype /Image" in pdf.content
    assert b"hello@harbour.example" in pdf.content and b"Bristol" in pdf.content

    paid = await client.post(f"/v1/bookings/{booking['id']}/payments", json={"method": "credit"},
                             headers=agent | {"Idempotency-Key": key()})
    assert paid.status_code == 200, paid.json()
    async with runtime().db.engine.connect() as conn:
        sent = (await conn.execute(text(
            "select payload from public.notifications_outbox where dedupe_key = :k"),
            {"k": f"booking_confirmed:{booking['id']}"})).scalar_one()
    assert sent["brand"] == "Harbour Holidays" and sent["_reply_to"] == "hello@harbour.example"
    receipt = await client.get(f"/v1/bookings/{booking['id']}/documents/receipt", headers=agent)
    assert b"Issued by Harbour Holidays" in receipt.content

    # Withdrawn: the brand stays saved but customers see the platform again (Atlas has none).
    assert (await allow(client, atlas, HARBOUR, False))["allow_branding"] is False
    pdf = await client.get(f"/v1/bookings/{booking['id']}/documents/itinerary", headers=agent)
    assert b"Harbour Holidays" not in pdf.content
    assert (await client.post("/v1/partner/branding/logo", headers=harbour,
                              files={"file": ("logo.png", png(), "image/png")})).status_code == 403
    assert (await client.delete("/v1/partner/branding/logo", headers=harbour)).status_code == 200

    # Only the direct parent decides; agents can't.
    res = await client.patch(f"/v1/reseller/downstream/{MERIDIAN}", headers=atlas, json={"allow_branding": True})
    assert res.status_code == 404
    assert (await client.put("/v1/partner/branding", headers=agent, json=HARBOUR_BRAND)).status_code == 403


async def test_branding_choice_when_creating_an_agency(client, as_user):
    atlas = as_user(ATLAS_OWNER)
    res = await client.post("/v1/reseller/downstream", headers=atlas, json={
        "relationship_type": "sub_agent", "legal_name": "Branded Tours Ltd", "country": "GB",
        "contact_name": "Bea Rand", "contact_email": f"bea-{uuid.uuid4().hex[:8]}@branded.example",
        "allow_branding": True})
    assert res.status_code == 201, res.json()
    new = [d for d in res.json()["downstream"] if d["name"] == "Branded Tours Ltd" and d["depth"] == 1]
    assert new and new[-1]["allow_branding"] is True
    # Partners further down are not shown the setting.
    assert all(d["allow_branding"] is None for d in res.json()["downstream"] if d["depth"] > 1)
