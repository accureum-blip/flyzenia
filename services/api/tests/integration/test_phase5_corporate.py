"""Phase 5: corporate travel — employees, policy, approvals, paying on account, cost allocation
(blueprint §4.3, §8.3, §9.3).

Seed: Northwind (corporate, pays on credit). Policy "Standard": economy (premium economy from 8 h),
1,500 GBP per traveller, 7 days ahead. Rules: over 2,000 GBP -> any approver (priority 10);
out of policy -> line manager (priority 50). Tom (traveller, Engineering) reports to Alex (approver).
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from tests.integration.test_phase3_agency import SKY_AGENT, key, saver, search

pytestmark = pytest.mark.integration

MGR = "travelmgr@northwind.local"
APPROVER = "approver@northwind.local"
TOM = "traveller@northwind.local"
FINANCE = "finance@flyzenia.local"
NORTHWIND = "30000000-0000-0000-0000-000000000003"
TOM_ID = "60000000-0000-0000-0000-000000000004"
ALEX_ID = "60000000-0000-0000-0000-000000000003"
ENG, SAL = "60000000-0000-0000-0000-0000000000c1", "60000000-0000-0000-0000-0000000000c2"
D = Decimal


@pytest.fixture(autouse=True)
async def credit_headroom(client, as_user):
    """Trips are paid on Northwind's credit account; keep room for them however often the suite has run."""
    funds = (await client.get(f"/v1/admin/partners/{NORTHWIND}/funds", headers=as_user(FINANCE))).json()["credit"]
    limit = max(D(funds["credit_limit"]), D(funds["used"]) + D(funds["held"]) + D(50000)).quantize(D("0.01"))
    res = await client.put(f"/v1/admin/partners/{NORTHWIND}/credit", headers=as_user(FINANCE),
                           json={"credit_limit": str(limit), "status": "active", "payment_terms_days": 30})
    assert res.status_code == 200, res.json()


async def offer(client, headers, **criteria):
    return saver((await search(client, headers, **criteria))["offers"])


async def cheap_business(client, headers, below=Decimal("1900")):
    for days in range(60, 120):
        day = (datetime.now(UTC).date() + timedelta(days=days)).isoformat()
        offers = (await search(client, headers, cabin="business", departure_date=day))["offers"]
        o = min(offers, key=lambda x: Decimal(x["price"]["total_amount"]))
        if Decimal(o["price"]["total_amount"]) < below:
            return o
    raise AssertionError("no business fare under the threshold")


async def check(client, headers, offer_id, employee_id=None):
    res = await client.post("/v1/corporate/policy-check", headers=headers,
                            json={"offer_id": offer_id, "employee_id": employee_id})
    assert res.status_code == 200, res.json()
    return res.json()


async def trip(client, headers, o, **body):
    return await client.post("/v1/corporate/trips", headers=headers | {"Idempotency-Key": key()},
                             json={"offer_id": o["id"], "expected_total": o["price"]["total_amount"], **body})


async def booking(client, headers, booking_id):
    return (await client.get(f"/v1/bookings/{booking_id}", headers=headers)).json()


async def decide(client, headers, approval_id, decision, note=None):
    return await client.post(f"/v1/corporate/approvals/{approval_id}/decision", headers=headers,
                             json={"decision": decision, "note": note})


async def credit_used(client, as_user) -> Decimal:
    res = await client.get(f"/v1/admin/partners/{NORTHWIND}/funds", headers=as_user(FINANCE))
    return D(res.json()["credit"]["used"])


async def outbox(template, reference):
    async with runtime().db.engine.connect() as conn:
        return [r.recipient for r in await conn.execute(text(
            "select recipient from public.notifications_outbox where template = :t and payload ->> 'reference' = :r"),
            {"t": template, "r": reference})]


# ------------------------------------------------------------------ set-up --
async def test_me_setup_and_access(client, as_user):
    me = (await client.get("/v1/corporate/me", headers=as_user(TOM))).json()
    assert me["company_name"] == "Northwind" and me["employee"]["id"] == TOM_ID
    assert me["employee"]["policy_name"] == "Standard" and me["employee"]["cost_centre_code"] == "ENG-100"
    assert me["employee"]["manager_name"] == "Alex Approver"
    assert (me["can_book_for_others"], me["can_approve"], me["can_manage"]) == (False, False, False)
    mgr = (await client.get("/v1/corporate/me", headers=as_user(MGR))).json()
    assert mgr["can_book_for_others"] and mgr["can_approve"] and mgr["can_manage"]

    s = (await client.get("/v1/corporate/setup", headers=as_user(TOM))).json()
    assert {c["code"] for c in s["cost_centres"]} >= {"ENG-100", "SAL-200", "ADM-900"}
    assert [p["name"] for p in s["policies"] if p["is_default"]] == ["Standard"]
    assert [r["name"] for r in s["approval_rules"] if r["status"] == "active"][:2] == ["Big-ticket trips",
                                                                                       "Out of policy"]
    assert not s["can_manage"]

    res = await client.post("/v1/corporate/cost-centres", headers=as_user(TOM), json={"code": "X-1", "name": "Xylophones"})
    assert res.status_code == 403
    res = await client.get("/v1/corporate/me", headers=as_user(SKY_AGENT))
    assert res.status_code == 403 and res.json()["code"] == "not_corporate"
    assert (await client.get("/v1/corporate/employees", headers=as_user(TOM))).status_code == 403


async def test_policy_defaults_and_archive_rules(client, as_user):
    mgr = as_user(MGR)
    name = f"Execs {uuid.uuid4().hex[:4]}"
    res = await client.post("/v1/corporate/policies", headers=mgr, json={
        "name": name, "max_cabin": "business", "blocked_carriers": ["vk", " zx "]})
    assert res.status_code == 201, res.json()
    p = next(x for x in res.json()["policies"] if x["name"] == name)
    assert p["blocked_carriers"] == ["VK", "ZX"] and not p["is_default"]
    standard = next(x for x in res.json()["policies"] if x["name"] == "Standard")
    body = {k: standard[k] for k in ("name", "max_cabin", "long_haul_minutes", "long_haul_max_cabin",
                                     "max_fare_amount", "min_advance_days", "refundable_only", "blocked_carriers",
                                     "notes")}
    res = await client.put(f"/v1/corporate/policies/{standard['id']}", headers=mgr,
                           json=body | {"is_default": True, "status": "archived"})
    assert res.status_code == 409 and res.json()["code"] == "policy_is_default"
    res = await client.put(f"/v1/corporate/policies/{p['id']}", headers=mgr, json={
        "name": name, "max_cabin": "business", "is_default": False, "status": "archived"})
    assert res.status_code == 200
    res = await client.post("/v1/corporate/approval-rules", headers=mgr, json={
        "name": "Bad", "trigger": "amount_over", "approver": "any_approver"})
    assert res.status_code == 422


async def test_employees(client, as_user):
    mgr = as_user(MGR)
    email = f"new-{uuid.uuid4().hex[:6]}@northwind.example"
    res = await client.post("/v1/corporate/employees", headers=mgr, json={
        "email": email, "given_name": "Nina", "family_name": "Newhire", "date_of_birth": "1992-02-02",
        "gender": "female", "nationality": "GB", "document_number": "P5554443", "document_expiry": "2033-01-01",
        "department_id": "60000000-0000-0000-0000-0000000000d2", "manager_employee_id": ALEX_ID})
    assert res.status_code == 201, res.json()
    nina = res.json()
    assert nina["document_number_masked"] == "•••• 4443" and nina["cost_centre_code"] == "SAL-200"
    assert nina["policy_name"] == "Standard" and nina["user_id"] is None
    res = await client.post("/v1/corporate/employees", headers=mgr, json={
        "email": email.upper(), "given_name": "Dup", "family_name": "Licate"})
    assert res.status_code == 409 and res.json()["code"] == "duplicate_email"

    # Alex reporting to Nina, who reports to Alex, would be a loop.
    alex = (await client.get(f"/v1/corporate/employees/{ALEX_ID}", headers=mgr)).json()
    body = {k: alex[k] for k in ("email", "title", "given_name", "family_name", "date_of_birth", "gender",
                                 "nationality", "employee_number", "job_title", "department_id")}
    res = await client.put(f"/v1/corporate/employees/{ALEX_ID}", headers=mgr,
                           json=body | {"manager_employee_id": nina["id"]})
    assert res.status_code == 422 and res.json()["code"] == "manager_cycle"
    # Editing without a passport number keeps the stored one.
    body = {k: nina[k] for k in ("email", "given_name", "family_name", "date_of_birth", "gender", "nationality",
                                 "department_id", "manager_employee_id")}
    res = await client.put(f"/v1/corporate/employees/{nina['id']}", headers=mgr, json=body | {"job_title": "AE"})
    assert res.status_code == 200 and res.json()["document_number_masked"] == "•••• 4443"

    # A traveller sees only themselves.
    assert (await client.get(f"/v1/corporate/employees/{TOM_ID}", headers=as_user(TOM))).status_code == 200
    assert (await client.get(f"/v1/corporate/employees/{nina['id']}", headers=as_user(TOM))).status_code == 404


# ------------------------------------------------------------------- trips --
async def test_in_policy_trip_is_paid_on_account(client, as_user):
    tom = as_user(TOM)
    o = await offer(client, tom)
    c = await check(client, tom, o["id"])
    assert c["in_policy"] and not c["approval_required"] and c["payment"] == "credit"
    used = await credit_used(client, as_user)

    res = await trip(client, tom, o)
    assert res.status_code == 201, res.json()
    b = await booking(client, tom, res.json()["id"])
    assert b["status"] == "ticketed", b["history"]
    assert b["payments"][0]["method"] == "credit"
    corp = b["corporate"]
    assert corp["employee_name"] == "Tom Traveller" and corp["approval_status"] == "not_required"
    assert [(a["cost_centre_code"], D(a["percent"])) for a in corp["allocations"]] == [("ENG-100", D(100))]
    assert await credit_used(client, as_user) > used
    # Listed among the traveller's own trips, but not in anyone's approvals inbox.
    mine = (await client.get("/v1/corporate/approvals?mine=true", headers=tom)).json()
    assert any(a["booking_id"] == b["id"] and a["status"] == "not_required" for a in mine)
    inbox = (await client.get("/v1/corporate/approvals", headers=as_user(APPROVER))).json()
    assert all(a["booking_id"] != b["id"] for a in inbox)


async def test_out_of_policy_trip_goes_to_the_line_manager(client, as_user):
    tom, alex = as_user(TOM), as_user(APPROVER)
    # Mock fares vary with the date: take a business fare below the seeded 2000 "Big-ticket trips" threshold so
    # that only the out-of-policy rule applies.
    o = await cheap_business(client, tom)
    c = await check(client, tom, o["id"])
    assert not c["in_policy"] and "cabin" in {v["code"] for v in c["violations"]}
    assert c["approval_required"] and c["approval_rule"] == "Out of policy" and c["approver_name"] == "Alex Approver"

    res = await trip(client, tom, o)
    assert res.status_code == 422 and res.json()["code"] == "reason_required"
    res = await trip(client, tom, o, reason="Client workshop; overnight flight")
    assert res.status_code == 201, res.json()
    b = res.json()
    assert b["status"] == "pending_approval" and b["can_pay"] is False
    assert b["corporate"]["approval_status"] == "pending" and b["corporate"]["can_withdraw"]
    assert await outbox("approval_requested", b["reference"]) == [APPROVER]
    approval_id = b["corporate"]["approval_id"]

    res = await decide(client, tom, approval_id, "approve")
    assert res.status_code == 403 and res.json()["code"] == "self_approval"
    inbox = (await client.get("/v1/corporate/approvals?status=pending", headers=alex)).json()
    mine = next(a for a in inbox if a["id"] == approval_id)
    assert mine["can_decide"] and mine["traveller_reason"].startswith("Client workshop")
    assert (await client.get("/v1/corporate/me", headers=alex)).json()["pending_approvals"] >= 1

    res = await decide(client, alex, approval_id, "approve", "OK for the workshop")
    assert res.status_code == 200, res.json()
    assert res.json()["status"] == "approved" and res.json()["decided_by_name"] == "Alex Approver"
    b = await booking(client, tom, b["id"])
    assert b["status"] == "ticketed", b["history"]
    assert [h["to_status"] for h in b["history"]][:3] == ["pending_approval", "pending_payment",
                                                         "payment_authorised"]
    assert await outbox("approval_decided", b["reference"]) == [TOM]
    res = await decide(client, alex, approval_id, "reject", "changed my mind")
    assert res.status_code == 409


async def test_rejection_and_withdrawal(client, as_user):
    tom, alex = as_user(TOM), as_user(APPROVER)
    o = await offer(client, tom, cabin="business")
    b = (await trip(client, tom, o, reason="Conference")).json()
    res = await decide(client, alex, b["corporate"]["approval_id"], "reject")
    assert res.status_code == 422, "a rejection needs a note"
    res = await decide(client, alex, b["corporate"]["approval_id"], "reject", "Please fly economy")
    assert res.status_code == 200 and res.json()["status"] == "rejected"
    assert (await booking(client, tom, b["id"]))["status"] == "approval_rejected"

    o = await offer(client, tom, cabin="business")
    b = (await trip(client, tom, o, reason="Conference")).json()
    res = await client.post(f"/v1/corporate/approvals/{b['corporate']['approval_id']}/withdraw", headers=alex)
    assert res.status_code == 403
    res = await client.post(f"/v1/corporate/approvals/{b['corporate']['approval_id']}/withdraw", headers=tom)
    assert res.status_code == 200 and res.json()["status"] == "cancelled"
    assert (await booking(client, tom, b["id"]))["status"] == "cancelled"


async def test_manager_books_for_employee_with_split_and_any_approver(client, as_user):
    mgr, tom, alex = as_user(MGR), as_user(TOM), as_user(APPROVER)
    ret = (datetime.now(UTC).date() + timedelta(days=67)).isoformat()
    o = await offer(client, mgr, cabin="first", return_date=ret)
    # A stricter amount rule, checked before the seeded ones, for the duration of the test.
    res = await client.post("/v1/corporate/approval-rules", headers=mgr, json={
        "name": "Test: over 1,000", "trigger": "amount_over", "amount_threshold": "1000",
        "approver": "any_approver", "priority": 5})
    assert res.status_code == 201, res.json()
    rule = next(r for r in res.json()["approval_rules"] if r["name"] == "Test: over 1,000" and r["status"] == "active")
    try:
        await _split_trip(client, as_user, o, mgr, tom, alex)
    finally:
        await client.put(f"/v1/corporate/approval-rules/{rule['id']}", headers=mgr, json={
            "name": rule["name"], "trigger": "amount_over", "amount_threshold": "1000", "approver": "any_approver",
            "priority": 5, "status": "archived"})


async def _split_trip(client, as_user, o, mgr, tom, alex):
    assert D(o["price"]["total_amount"]) > 1000
    c = await check(client, mgr, o["id"], TOM_ID)
    assert c["approval_rule"] == "Test: over 1,000" and c["approver_name"] is None

    res = await trip(client, mgr, o, employee_id=TOM_ID, reason="Board meeting",
                     allocations=[{"cost_centre_id": ENG, "percent": "90"}])
    assert res.status_code == 422, "allocations must total 100"
    res = await trip(client, mgr, o, employee_id=TOM_ID, reason="Board meeting", allocations=[
        {"cost_centre_id": ENG, "percent": "60"},
        {"cost_centre_id": SAL, "percent": "40", "project_code": "PRJ-7"}])
    assert res.status_code == 201, res.json()
    b = res.json()
    split = {a["cost_centre_code"]: D(a["amount"]) for a in b["corporate"]["allocations"]}
    assert sum(split.values()) == D(b["total_amount"])
    assert b["corporate"]["approver_name"] is None

    # Tom travels, so he sees the trip, but he cannot decide it; any approver can.
    assert (await client.get(f"/v1/bookings/{b['id']}", headers=tom)).status_code == 200
    assert (await client.get(f"/v1/bookings/{b['id']}", headers=as_user(SKY_AGENT))).status_code == 404
    mine = (await client.get("/v1/corporate/approvals?mine=true", headers=tom)).json()
    assert any(a["booking_id"] == b["id"] and not a["can_decide"] for a in mine)
    res = await decide(client, mgr, b["corporate"]["approval_id"], "approve")
    assert res.status_code == 403, "the booker cannot approve"
    res = await decide(client, alex, b["corporate"]["approval_id"], "approve")
    assert res.status_code == 200
    assert (await booking(client, tom, b["id"]))["status"] == "ticketed"

    today = datetime.now(UTC).date().isoformat()
    report = (await client.get(f"/v1/corporate/spend?from={today}&to={today}", headers=mgr)).json()
    lines = {(x["cost_centre_code"], x["project_code"]): D(x["amount"]) for x in report["lines"]}
    assert lines[("SAL-200", "PRJ-7")] >= split["SAL-200"], "earlier runs today add to the line"
    assert D(report["total"]) == sum(lines.values())
    assert (await client.get("/v1/corporate/spend", headers=tom)).status_code == 403


async def test_approval_after_the_offer_expired_reprices_the_same_flights(client, as_user):
    tom, alex, mgr = as_user(TOM), as_user(APPROVER), as_user(MGR)
    o = await cheap_business(client, tom)
    b = (await trip(client, tom, o, reason="Site visit")).json()
    approval_id = b["corporate"]["approval_id"]
    assert (await client.get(f"/v1/corporate/approvals/{approval_id}", headers=alex)).json()["expires_at"] > \
        b["offer_expires_at"], "the approval outlives the airline's offer"
    async with runtime().db.engine.begin() as conn:   # the airline's 30-minute offer lapses while waiting
        await conn.execute(text("update public.bookings set offer_expires_at = now() - interval '1 minute' "
                                "where id = :id"), {"id": b["id"]})

    res = await decide(client, alex, approval_id, "approve", "Go ahead")
    assert res.status_code == 200, res.json()
    a = res.json()
    assert a["status"] == "approved" and a["booking_id"] != b["id"]
    old, new = await booking(client, tom, b["id"]), await booking(client, tom, a["booking_id"])
    assert old["status"] == "cancelled" and new["reference"] in old["cancellation_reason"]
    assert new["status"] == "ticketed", new["history"]
    assert D(new["total_amount"]) <= D(b["total_amount"])
    assert [x["cost_centre_code"] for x in new["corporate"]["allocations"]] == \
        [x["cost_centre_code"] for x in b["corporate"]["allocations"]]

    # Spend is net of refunds: cancelling the trip shows what came back.
    today = datetime.now(UTC).date().isoformat()
    before = (await client.get(f"/v1/corporate/spend?from={today}&to={today}", headers=mgr)).json()
    res = await client.post(f"/v1/bookings/{new['id']}/cancel", headers=mgr | {"Idempotency-Key": key()},
                            json={"reason": "trip called off"})
    assert res.status_code in (200, 202), res.json()
    assert (await booking(client, tom, new["id"]))["status"] == "cancelled"
    after = (await client.get(f"/v1/corporate/spend?from={today}&to={today}", headers=mgr)).json()
    assert D(after["total"]) < D(before["total"])
    eng = next(x for x in after["lines"] if x["cost_centre_code"] == "ENG-100" and x["project_code"] is None)
    assert D(eng["refunded"]) > 0 and eng["cancelled_trips"] >= 1
    assert D(eng["amount"]) == D(eng["gross"]) - D(eng["refunded"])


async def test_approval_window_expiry(client, as_user):
    tom, alex = as_user(TOM), as_user(APPROVER)
    first = (await trip(client, tom, await offer(client, tom, cabin="business"), reason="Site visit")).json()
    second = (await trip(client, tom, await offer(client, tom, cabin="business"), reason="Site visit")).json()
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("update public.corporate_booking_approvals set expires_at = now() - interval '1 minute' "
                                "where booking_id = any(:ids)"), {"ids": [first["id"], second["id"]]})
    res = await decide(client, alex, first["corporate"]["approval_id"], "approve")
    assert res.status_code == 409 and res.json()["code"] == "approval_expired"

    from app.modules.corporate.trips import expire_approvals
    assert await expire_approvals() >= 2
    for b in (first, second):
        b = await booking(client, tom, b["id"])
        assert b["status"] == "expired" and b["corporate"]["approval_status"] == "expired"


async def _new_colleague(publishable_key) -> tuple[str, str]:
    """A Northwind traveller without approval rights (id, email)."""
    import httpx

    from app.core.config import get_settings

    email = f"cover-{uuid.uuid4().hex[:8]}@northwind.example"
    async with httpx.AsyncClient(timeout=10) as http:
        res = await http.post(f"{get_settings().supabase_url}/auth/v1/signup", headers={"apikey": publishable_key},
                              json={"email": email, "password": "Password123!"})
        assert res.status_code == 200, res.text
    uid = res.json()["user"]["id"]
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("update public.user_profiles set actor_type = 'corporate_user', partner_id = :p, "
                                "full_name = 'Casey Cover' where id = :u"), {"p": NORTHWIND, "u": uid})
        await conn.execute(text("insert into public.b2b_partner_users (partner_id, user_id, status, activated_at) "
                                "values (:p, :u, 'active', now())"), {"p": NORTHWIND, "u": uid})
        await conn.execute(text(
            "insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id) "
            "select :u, id, 'partner', :p from public.roles where code = 'corporate_traveller' and tenant_id is null"),
            {"p": NORTHWIND, "u": uid})
    return uid, email


async def test_delegation_and_reminders(client, as_user, publishable_key):
    tom, alex = as_user(TOM), as_user(APPROVER)
    cover_id, cover_email = await _new_colleague(publishable_key)
    cover = as_user(cover_email)
    ends = (datetime.now(UTC) + timedelta(days=7)).isoformat()

    # Tom cannot hand over Alex's approvals; Alex can.
    res = await client.post("/v1/corporate/delegations", headers=tom,
                            json={"delegator_user_id": ALEX_ID, "delegate_user_id": cover_id, "ends_at": ends})
    assert res.status_code == 403
    res = await client.post("/v1/corporate/delegations", headers=alex,
                            json={"delegate_user_id": cover_id, "ends_at": ends, "note": "Holiday"})
    assert res.status_code == 201, res.json()
    delegation = next(d for d in res.json() if d["delegate_user_id"] == cover_id and d["active"])
    res = await client.post("/v1/corporate/delegations", headers=alex,
                            json={"delegate_user_id": cover_id, "ends_at": ends})
    assert res.status_code == 409 and res.json()["code"] == "overlapping"

    try:
        # A request for Alex reaches the cover too, who can decide it.
        b = (await trip(client, tom, await cheap_business(client, tom), reason="Customer visit")).json()
        approval_id = b["corporate"]["approval_id"]
        assert set(await outbox("approval_requested", b["reference"])) == {APPROVER, cover_email}
        inbox = (await client.get("/v1/corporate/approvals?status=pending", headers=cover)).json()
        assert next(a for a in inbox if a["id"] == approval_id)["can_decide"]

        # Waiting too long: one reminder to the approver and the cover.
        async with runtime().db.engine.begin() as conn:
            await conn.execute(text("update public.corporate_booking_approvals set created_at = now() - interval "
                                    "'5 hours' where id = :id"), {"id": approval_id})
        from app.modules.corporate.trips import approval_reminders
        assert await approval_reminders() >= 2
        assert set(await outbox("approval_reminder", b["reference"])) == {APPROVER, cover_email}
        await approval_reminders()
        assert len(await outbox("approval_reminder", b["reference"])) == 2, "only once"

        res = await decide(client, cover, approval_id, "approve", "Approved while Alex is away")
        assert res.status_code == 200 and res.json()["decided_by_name"] == "Casey Cover", res.json().get("detail")
    finally:
        res = await client.post(f"/v1/corporate/delegations/{delegation['id']}/end", headers=alex)
        assert res.status_code == 200
    # Cover ended: the colleague no longer sees Alex's requests.
    b = (await trip(client, tom, await cheap_business(client, tom), reason="Customer visit")).json()
    inbox = (await client.get("/v1/corporate/approvals?status=pending", headers=cover)).json()
    assert all(a["id"] != b["corporate"]["approval_id"] for a in inbox)
    await client.post(f"/v1/corporate/approvals/{b['corporate']['approval_id']}/withdraw", headers=tom)


async def test_staff_view_of_corporate_setup(client, as_user):
    res = await client.get(f"/v1/admin/partners/{NORTHWIND}/corporate", headers=as_user("b2b@flyzenia.local"))
    assert res.status_code == 200, res.json()
    v = res.json()
    assert not v["can_manage"] and v["employees_active"] >= 2
    assert {"ENG-100", "SAL-200"} <= {c["code"] for c in v["cost_centres"]}
    assert len(v["approval_rules"]) >= 2 and v["policies"]
    assert (await client.get(f"/v1/admin/partners/{NORTHWIND}/corporate", headers=as_user(MGR))).status_code == 403
