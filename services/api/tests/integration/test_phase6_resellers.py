"""Phase 6: wholesaler / reseller network — terms, downstream pricing and attribution, earnings, restricted
views and statements (blueprint P5).

Seed: Atlas Wholesale (root) -> Harbour Travel (sub-reseller, +2 %) -> Meridian Travel (sub-agent, +1 % and
5 GBP per passenger). All GBP; Meridian pays on credit.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from tests.integration.test_phase3_agency import ADULT, B2B, SKY_OWNER, key, new_customer, saver, search

pytestmark = pytest.mark.integration

ATLAS_OWNER = "owner@atlas.local"
HARBOUR_OWNER = "owner@harbour.local"
MERIDIAN_AGENT = "agent@meridian.local"
FINANCE = "finance@flyzenia.local"
ATLAS = "30000000-0000-0000-0000-000000000004"
HARBOUR = "30000000-0000-0000-0000-000000000005"
MERIDIAN = "30000000-0000-0000-0000-000000000006"
D = Decimal
HARBOUR_TERMS = {"markup_percent": "1", "markup_fixed": "5", "per_passenger": True, "note": "Standard sub-agent terms"}


async def network(client, headers):
    res = await client.get("/v1/reseller/network", headers=headers)
    assert res.status_code == 200, res.json()
    return res.json()


async def meridian_booking(client, as_user, adults=1, ref=None):
    agent = as_user(MERIDIAN_AGENT)
    customer = await new_customer(client, agent, "Meridian Client Ltd")
    offer = saver((await search(client, agent, adults=adults))["offers"])
    passengers = [ADULT | {"given_name": "Pax" + "abc"[i], "document_number": f"M{i}000000"} for i in range(adults)]
    res = await client.post("/v1/partner/bookings", headers=agent | {"Idempotency-Key": key()},
                            json={"offer_id": offer["id"], "customer_id": customer["id"], "passengers": passengers,
                                  "expected_total": offer["price"]["total_amount"], "downstream_reference": ref})
    assert res.status_code == 201, res.json()
    return offer, res.json()


async def snapshot(booking_id):
    async with runtime().db.engine.connect() as conn:
        return (await conn.execute(text(
            "select base_amount, discount_amount, markup_amount, fees_amount, reseller_markup_amount, "
            "agency_markup_amount, total_amount, reseller_markups from public.booking_commercial_snapshots "
            "where booking_id = :b"), {"b": booking_id})).one()


async def test_network_views_from_each_level(client, as_user):
    atlas = await network(client, as_user(ATLAS_OWNER))
    assert atlas["upstream"] == [] and atlas["can_manage"] and atlas["can_refer"]
    by_id = {d["partner_id"]: d for d in atlas["downstream"]}
    harbour, meridian = by_id[HARBOUR], by_id[MERIDIAN]
    assert harbour["depth"] == 1 and harbour["account_reference"] == "ATL-HTN-01"
    assert D(harbour["terms"]["markup_percent"]) == 2
    # Two levels down: visible, but its contract with Harbour is not Atlas's business.
    assert meridian["depth"] == 2 and meridian["parent_name"] == "Harbour Travel"
    assert meridian["terms"] is None and meridian["account_reference"] is None

    harbour_view = await network(client, as_user(HARBOUR_OWNER))
    assert [(u["name"], u["depth"]) for u in harbour_view["upstream"]] == [("Atlas Wholesale", 1)]
    assert D(harbour_view["upstream"][0]["terms"]["markup_percent"]) == 2
    assert [d["partner_id"] for d in harbour_view["downstream"]] == [MERIDIAN]

    # A travel agent holds neither resellers.manage nor reports.read.
    assert (await client.get("/v1/reseller/network", headers=as_user(MERIDIAN_AGENT))).status_code == 403
    # Corporate accounts have no reseller network.
    assert (await client.get("/v1/reseller/network",
                             headers=as_user("travelmgr@northwind.local"))).status_code == 403


async def test_downstream_sale_carries_upstream_markups_to_ticketing(client, as_user):
    agent = as_user(MERIDIAN_AGENT)
    ref = f"MER-{uuid.uuid4().hex[:6]}"
    offer, b = await meridian_booking(client, as_user, adults=2, ref=ref)
    s = await snapshot(b["id"])
    platform_net = s.base_amount - s.discount_amount + s.markup_amount + s.fees_amount
    atlas_cut = (platform_net * D("0.02")).quantize(D("0.01"))
    harbour_cut = ((platform_net + atlas_cut) * D("0.01")).quantize(D("0.01")) + D(10)   # 5 GBP x 2
    assert [(m["partner_id"], D(m["amount"])) for m in s.reseller_markups] == [(ATLAS, atlas_cut),
                                                                              (HARBOUR, harbour_cut)]
    assert s.reseller_markup_amount == atlas_cut + harbour_cut
    net = D(offer["price"]["partner"]["net_amount"])
    assert net == platform_net + atlas_cut + harbour_cut
    assert b["downstream_reference"] == ref

    async with runtime().db.engine.connect() as conn:
        path = (await conn.execute(text("select reseller_path, parent_partner_id from public.bookings where id = :b"),
                                   {"b": b["id"]})).one()
    assert [str(x) for x in path.reseller_path] == [ATLAS, HARBOUR] and str(path.parent_partner_id) == HARBOUR

    res = await client.post(f"/v1/bookings/{b['id']}/payments", json={"method": "credit"},
                            headers=agent | {"Idempotency-Key": key()})
    assert res.status_code in (200, 201), res.json()
    booked = (await client.get(f"/v1/bookings/{b['id']}", headers=agent)).json()
    assert booked["status"] == "ticketed", booked["history"]
    assert D(booked["partner_pricing"]["net_amount"]) == net

    async with runtime().db.engine.connect() as conn:
        earned = dict((await conn.execute(text(
            "select partner_id::text, amount from public.b2b_earnings where booking_id = :b "
            "and kind = 'reseller_markup'"), {"b": b["id"]})).all())
        unbalanced = (await conn.execute(text(
            "select count(*) from public.ledger_transactions t where t.booking_id = :b and "
            "(select sum(e.amount) from public.ledger_entries e where e.transaction_id = t.id) <> 0"), {"b": b["id"]})).scalar_one()
    assert earned == {ATLAS: atlas_cut, HARBOUR: harbour_cut} and unbalanced == 0

    # Restricted downstream views: the sale, the seller's net and my markup; nobody's travellers or customers.
    for who, depth, cut in ((ATLAS_OWNER, 2, atlas_cut), (HARBOUR_OWNER, 1, harbour_cut)):
        rows = (await client.get("/v1/reseller/bookings", params={"reference": ref}, headers=as_user(who))).json()
        assert len(rows) == 1, rows
        row = rows[0]
        assert row["partner_name"] == "Meridian Travel" and row["depth"] == depth and row["passengers"] == 2
        assert D(row["net_amount"]) == net and D(row["my_markup_amount"]) == cut
        assert row["my_markup_status"] == "earned"
        assert not {"customer_name", "passengers_names", "contact_email", "total_amount"} & row.keys()
        assert "Pax" not in str(row) and "Meridian Client" not in str(row)
        # The booking itself (with personal data) stays private to Meridian.
        assert (await client.get(f"/v1/bookings/{b['id']}", headers=as_user(who))).status_code == 404

    sky = (await client.get("/v1/reseller/bookings", params={"reference": ref}, headers=as_user(SKY_OWNER))).json()
    assert sky == []

    stmt = (await client.get("/v1/reseller/statement", headers=as_user(ATLAS_OWNER))).json()
    line = next(x for x in stmt["lines"] if x["partner_id"] == MERIDIAN)
    assert line["depth"] == 2 and D(line["my_markup"]) >= atlas_cut and D(stmt["earned_unpaid"]) >= atlas_cut

    # Upstream earnings are paid out like commission.
    res = await client.post(f"/v1/admin/partners/{HARBOUR}/earnings/payouts",
                            headers=as_user(FINANCE) | {"Idempotency-Key": key()})
    assert res.status_code in (200, 201), res.json()
    rows = (await client.get("/v1/reseller/bookings", params={"reference": ref},
                             headers=as_user(HARBOUR_OWNER))).json()
    assert rows[0]["my_markup_status"] == "paid"
    stmt = (await client.get("/v1/partner/earnings", headers=as_user(HARBOUR_OWNER))).json()
    item = next(e for e in stmt["items"] if e["booking_id"] == b["id"])
    assert item["kind"] == "reseller_markup" and D(item["amount"]) == harbour_cut and item["status"] == "paid"
    assert D(stmt["reseller_markup_earned"]) >= harbour_cut


async def test_terms_changes_are_versioned_and_limited_to_direct_children(client, as_user):
    harbour = as_user(HARBOUR_OWNER)
    try:
        res = await client.put(f"/v1/reseller/downstream/{MERIDIAN}/terms", headers=harbour,
                               json={"markup_percent": "3", "markup_fixed": "0", "per_passenger": True})
        assert res.status_code == 200, res.json()
        current = next(d for d in res.json()["downstream"] if d["partner_id"] == MERIDIAN)["terms"]
        assert D(current["markup_percent"]) == 3
        history = (await client.get(f"/v1/reseller/downstream/{MERIDIAN}/terms", headers=harbour)).json()
        assert len(history) >= 2 and history[0]["effective_to"] is None and history[1]["effective_to"] is not None

        # New terms apply to new searches.
        _, b = await meridian_booking(client, as_user)
        s = await snapshot(b["id"])
        assert D(s.reseller_markups[1]["percent"]) == 3 and D(s.reseller_markups[1]["fixed_amount"]) == 0
    finally:
        res = await client.put(f"/v1/reseller/downstream/{MERIDIAN}/terms", headers=harbour, json=HARBOUR_TERMS)
        assert res.status_code == 200

    # Atlas cannot change Harbour's contract with Meridian; Meridian cannot change anything.
    res = await client.put(f"/v1/reseller/downstream/{MERIDIAN}/terms", headers=as_user(ATLAS_OWNER),
                           json={"markup_percent": "9"})
    assert res.status_code == 404
    res = await client.put(f"/v1/reseller/downstream/{MERIDIAN}/terms", headers=as_user(MERIDIAN_AGENT),
                           json={"markup_percent": "0"})
    assert res.status_code == 403
    res = await client.put(f"/v1/reseller/downstream/{HARBOUR}/terms", headers=as_user(ATLAS_OWNER),
                           json={"markup_percent": "60"})
    assert res.status_code == 422

    res = await client.patch(f"/v1/reseller/downstream/{HARBOUR}", headers=as_user(ATLAS_OWNER),
                             json={"account_reference": "ATL-HTN-01"})
    assert res.status_code == 200


async def test_refer_a_downstream_partner_and_hierarchy_rules(client, as_user):
    atlas, staff = as_user(ATLAS_OWNER), as_user(B2B)
    email = f"ops-{uuid.uuid4().hex[:8]}@downstream.example"
    res = await client.post("/v1/reseller/downstream", headers=atlas, json={
        "relationship_type": "sub_agent", "legal_name": "Downstream Tours Ltd", "country": "GB",
        "contact_name": "Dee Stream", "contact_email": email, "account_reference": "ATL-DST-9",
        "terms": {"markup_percent": "1.5", "markup_fixed": "0"}})
    assert res.status_code == 201, res.json()
    new = next(d for d in res.json()["downstream"] if d["account_reference"] == "ATL-DST-9"
               and d["status"] == "applied" and d["name"] == "Downstream Tours Ltd")
    assert new["depth"] == 1 and new["partner_type"] == "agency" and D(new["terms"]["markup_percent"]) == D("1.5")

    detail = (await client.get(f"/v1/admin/partners/{new['partner_id']}", headers=staff)).json()
    assert detail["created_via"] == "reseller" and detail["currency"] == "GBP"
    assert "Referred by Atlas Wholesale Ltd" in detail["profile"]["notes"]
    rel = next(r for r in detail["relationships"] if r["child_partner_id"] == new["partner_id"])
    assert rel["account_reference"] == "ATL-DST-9" and D(rel["terms_markup_percent"]) == D("1.5")

    res = await client.post("/v1/reseller/downstream", headers=atlas, json={
        "relationship_type": "sub_agent", "legal_name": "Duplicate Ltd", "country": "GB", "contact_name": "Dup",
        "contact_email": email})
    assert res.status_code == 409

    # Meridian is an agency without hierarchy; Harbour (a wholesaler) may add a level, but not a fourth.
    res = await client.post("/v1/reseller/downstream", headers=as_user(MERIDIAN_AGENT), json={
        "relationship_type": "sub_agent", "legal_name": "Nope Ltd", "country": "GB", "contact_name": "No",
        "contact_email": f"no-{uuid.uuid4().hex[:6]}@x.example"})
    assert res.status_code == 403

    # Staff linking follows the same rules: same currency, at most three levels.
    async def staff_partner(currency):
        res = await client.post("/v1/admin/partners", headers=staff | {"Idempotency-Key": key()}, json={
            "partner_type": "agency", "legal_name": f"Loose Agency {uuid.uuid4().hex[:4]}", "country": "GB",
            "currency": currency, "contact_name": "Lou Loose",
            "contact_email": f"lou-{uuid.uuid4().hex[:6]}@loose.example", "invite_owner": False})
        assert res.status_code == 201, res.json().get("errors")
        return res.json()["id"]

    usd = await staff_partner("USD")
    res = await client.post(f"/v1/admin/partners/{ATLAS}/relationships", headers=staff,
                            json={"child_partner_id": usd, "relationship_type": "sub_agent"})
    assert res.status_code == 422 and res.json()["code"] == "currency_mismatch"

    gbp = await staff_partner("GBP")
    settings = (await client.get(f"/v1/admin/partners/{MERIDIAN}", headers=staff)).json()["settings"]
    settings = {k: v for k, v in settings.items() if k != "pricing_profile_id"}
    await client.put(f"/v1/admin/partners/{MERIDIAN}/settings", headers=staff, json=settings | {"hierarchy_enabled": True})
    try:
        res = await client.post(f"/v1/admin/partners/{MERIDIAN}/relationships", headers=staff,
                                json={"child_partner_id": gbp, "relationship_type": "sub_agent"})
        assert res.status_code == 409 and res.json()["code"] == "too_deep"
    finally:
        await client.put(f"/v1/admin/partners/{MERIDIAN}/settings", headers=staff, json=settings)


async def test_suspended_upstream_partner_stops_downstream_sales(client, as_user):
    staff = as_user(B2B)
    res = await client.post(f"/v1/admin/partners/{HARBOUR}/transitions", headers=staff,
                            json={"action": "suspend", "reason": "phase 6 test"})
    assert res.status_code == 200, res.json()
    try:
        res = await client.post("/v1/flights/search", headers=as_user(MERIDIAN_AGENT),
                                json={"origin": "LHR", "destination": "DXB", "departure_date": "2027-03-01",
                                      "adults": 1})
        assert res.status_code == 403 and res.json()["code"] == "upstream_inactive"
    finally:
        res = await client.post(f"/v1/admin/partners/{HARBOUR}/transitions", headers=staff,
                                json={"action": "reinstate"})
        assert res.status_code == 200, res.json()


async def test_corporate_client_carries_agency_markup_with_route_override(client, as_user):
    """A TMC (agency) above a corporate customer earns its markup on the company's trips; staff set the terms."""
    staff, tom = as_user(B2B), as_user("traveller@northwind.local")
    skyline, northwind = "30000000-0000-0000-0000-000000000001", "30000000-0000-0000-0000-000000000003"
    dep = (date.today() + timedelta(days=45)).isoformat()

    async def saver_total(dest):
        res = await client.post("/v1/flights/search", headers=tom, json={
            "origin": "LHR", "destination": dest, "departure_date": dep, "adults": 1})
        assert res.status_code == 200, res.json()
        return D(next(o for o in res.json()["offers"] if o["fare"]["brand"] == "Saver")["price"]["total_amount"])

    before = {d: await saver_total(d) for d in ("DXB", "JFK")}
    settings = (await client.get(f"/v1/admin/partners/{skyline}", headers=staff)).json()["settings"]
    settings = {k: v for k, v in settings.items() if k != "pricing_profile_id"}
    await client.put(f"/v1/admin/partners/{skyline}/settings", headers=staff, json=settings | {"hierarchy_enabled": True})
    rel_id = None
    try:
        res = await client.post(f"/v1/admin/partners/{skyline}/relationships", headers=staff,
                                json={"child_partner_id": northwind, "relationship_type": "corporate_client"})
        assert res.status_code == 201, res.json()
        rel_id = res.json()["id"]
        terms = {"markup_percent": "2", "markup_fixed": "0", "per_passenger": True, "note": "TMC fee",
                 "overrides": [{"destination": "DXB", "markup_percent": "10"}]}
        assert (await client.put(f"/v1/admin/partners/{skyline}/relationships/{rel_id}/terms",
                                 headers=as_user("agent@skyline.local"), json=terms)).status_code == 403
        res = await client.put(f"/v1/admin/partners/{skyline}/relationships/{rel_id}/terms", headers=staff, json=terms)
        assert res.status_code == 200, res.json()
        assert res.json()[0]["overrides"][0]["destination"] == "DXB"
        bad = terms | {"overrides": [{"markup_percent": "3"}]}
        res = await client.put(f"/v1/admin/partners/{skyline}/relationships/{rel_id}/terms", headers=staff, json=bad)
        assert res.status_code == 422, "an override needs a carrier or route"

        after = {d: await saver_total(d) for d in ("DXB", "JFK")}
        assert abs(after["DXB"] / before["DXB"] - D("1.10")) < D("0.001"), (before, after)
        assert abs(after["JFK"] / before["JFK"] - D("1.02")) < D("0.001"), (before, after)
        rel = next(r for r in (await client.get(f"/v1/admin/partners/{skyline}", headers=staff)).json()["relationships"]
                   if r["id"] == rel_id)
        assert rel["terms_overrides"] == 1 and D(rel["terms_markup_percent"]) == 2
    finally:
        if rel_id:
            await client.delete(f"/v1/admin/partners/{skyline}/relationships/{rel_id}", headers=staff)
        await client.put(f"/v1/admin/partners/{skyline}/settings", headers=staff, json=settings)
    assert await saver_total("DXB") == before["DXB"]
