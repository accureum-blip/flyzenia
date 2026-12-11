"""Support tickets: who sees what, conversation flow, internal notes, assignment, SLA."""

import pytest
from sqlalchemy import text

from app.core.runtime import runtime

pytestmark = pytest.mark.integration

OPS = "ops@flyzenia.local"            # operations_admin: support.read + support.manage
AGENT = "agent@skyline.local"         # partner agent: raises tickets as requester
OWNER = "owner@skyline.local"         # partner owner: support.read for the partner
CUSTOMER = "customer@flyzenia.local"


async def _outbox(template: str, recipient: str) -> int:
    async with runtime().db.engine.connect() as conn:
        return (await conn.execute(text(
            "select count(*) from public.notifications_outbox where template = :t and recipient = :r"),
            {"t": template, "r": recipient})).scalar_one()


async def test_ticket_lifecycle(client, as_user):
    agent, owner, ops, customer = as_user(AGENT), as_user(OWNER), as_user(OPS), as_user(CUSTOMER)
    sent_before = await _outbox("support_reply", AGENT)

    res = await client.post("/v1/support/tickets", headers=agent, json={
        "subject": "Name correction needed", "category": "booking_change", "priority": "high",
        "message": "Passenger surname is misspelt: Smiht should be Smith."})
    assert res.status_code == 201, res.json()
    t = res.json()
    assert t["reference"].startswith("SP") and t["status"] == "open" and t["partner_name"]
    assert t["requester_email"] == AGENT and len(t["messages"]) == 1 and t["can_manage"] is False
    url = f"/v1/support/tickets/{t['id']}"

    # visibility: the partner owner sees it, another customer does not
    assert (await client.get(url, headers=owner)).status_code == 200
    assert (await client.get(url, headers=customer)).status_code == 404
    mine = (await client.get("/v1/support/tickets", headers=agent)).json()
    assert mine["view"] in ("requester", "partner") and any(i["id"] == t["id"] for i in mine["items"])
    queue = (await client.get("/v1/support/tickets?status=active", headers=ops)).json()
    assert queue["view"] == "staff" and any(i["id"] == t["id"] for i in queue["items"])

    # staff: internal note (hidden from the requester), then a reply (emails the requester)
    res = await client.post(f"{url}/messages", headers=ops, json={"body": "Check fare rules first", "internal": True})
    assert res.status_code == 201 and res.json()["status"] == "open"
    res = await client.post(f"{url}/messages", headers=ops, json={"body": "We've asked the airline to correct it."})
    staff_view = res.json()
    assert staff_view["status"] == "waiting_on_requester" and staff_view["first_response_at"]
    assert any(m["is_internal"] for m in staff_view["messages"])
    for who in (agent, owner):
        seen = (await client.get(url, headers=who)).json()
        assert not any(m["is_internal"] or "fare rules" in m["body"] for m in seen["messages"])
    assert await _outbox("support_reply", AGENT) == sent_before + 1

    # requester replies -> reopened; requesters cannot add notes or re-prioritise
    res = await client.post(f"{url}/messages", headers=agent, json={"body": "Thanks, any update?"})
    assert res.json()["status"] == "open"
    assert (await client.post(f"{url}/messages", headers=agent, json={"body": "x", "internal": True})).status_code == 403
    assert (await client.patch(url, headers=agent, json={"priority": "urgent"})).status_code == 403

    # assignment: only support staff
    assignees = (await client.get("/v1/support/assignees", headers=ops)).json()
    assert assignees
    res = await client.patch(url, headers=ops, json={"assigned_to_user_id": assignees[0]["id"], "priority": "urgent"})
    assert res.status_code == 200 and res.json()["assigned_to_name"] == assignees[0]["name"]
    assert res.json()["priority"] == "urgent"
    assert any(m["author_kind"] == "system" and "Assigned to" in m["body"] for m in res.json()["messages"])
    async with runtime().db.engine.connect() as conn:
        agent_id = (await conn.execute(text("select id from public.user_profiles where email = :e"),
                                       {"e": AGENT})).scalar_one()
    bad = await client.patch(url, headers=ops, json={"assigned_to_user_id": str(agent_id)})
    assert bad.status_code == 422
    assert (await client.get("/v1/support/assignees", headers=agent)).status_code == 403

    # requester closes; replying to a closed ticket is refused
    res = await client.patch(url, headers=agent, json={"status": "closed"})
    assert res.status_code == 200 and res.json()["status"] == "closed" and res.json()["resolved_at"]
    assert (await client.post(f"{url}/messages", headers=agent, json={"body": "one more"})).status_code == 422


async def test_on_behalf_overdue_and_booking_checks(client, as_user):
    ops, customer = as_user(OPS), as_user(CUSTOMER)
    res = await client.post("/v1/support/tickets", headers=ops, json={
        "subject": "Caller asked about baggage", "category": "other", "priority": "urgent",
        "message": "Phone call: wants to add a bag.", "requester_name": "Pat Caller",
        "requester_email": "pat.caller@example.com"})
    assert res.status_code == 201, res.json()
    t = res.json()
    assert t["requester_name"] == "Pat Caller" and t["last_message_by"] == "staff"
    assert await _outbox("support_ticket_created", "pat.caller@example.com") >= 1

    # make it overdue: no first response yet, SLA in the past
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("update public.support_tickets set sla_due_at = now() - interval '1 hour' "
                                "where id = :id"), {"id": t["id"]})
    overdue = (await client.get("/v1/support/tickets?overdue=true", headers=ops)).json()
    assert any(i["id"] == t["id"] and i["sla_breached"] for i in overdue["items"])
    assert overdue["counts"]["overdue"] >= 1

    # only staff raise tickets for someone else; bookings must be visible to the caller
    res = await client.post("/v1/support/tickets", headers=customer, json={
        "subject": "Help", "message": "hi", "requester_name": "Someone Else"})
    assert res.status_code == 403
    res = await client.post("/v1/support/tickets", headers=customer, json={
        "subject": "Where is my ticket?", "message": "hi", "booking_reference": "FZNOPE00"})
    assert res.status_code == 422

    own = await client.post("/v1/support/tickets", headers=customer, json={
        "subject": "Seat request", "category": "other", "message": "Window seat please"})
    assert own.status_code == 201 and own.json()["partner_name"] is None
    listed = (await client.get("/v1/support/tickets?status=all", headers=customer)).json()
    assert listed["view"] == "requester" and {i["requester_email"] for i in listed["items"]} == {CUSTOMER}
    search = (await client.get(f"/v1/support/tickets?status=all&q={own.json()['reference']}", headers=ops)).json()
    assert [i["id"] for i in search["items"]] == [own.json()["id"]]
