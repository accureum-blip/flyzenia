"""Phase 2: partner onboarding, hierarchy permissions, isolation (blueprint §5, §6.2, §8.1)."""

import os
import re
import uuid
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import text

from app.core import ratelimit
from app.core.config import get_settings
from app.core.errors import Conflict, TooManyRequests
from app.core.runtime import runtime
from app.core.scanner import EICAR
from app.modules.admin.service import _keep_a_partner_owner

pytestmark = pytest.mark.integration

ADMIN = "admin@flyzenia.local"
B2B = "b2b@flyzenia.local"
OPS = "ops@flyzenia.local"
SKY_OWNER = "owner@skyline.local"
SKY_AGENT = "agent@skyline.local"
SKY_BRANCH_MGR = "branchmgr@skyline.local"
SKYLINE = "30000000-0000-0000-0000-000000000001"
SKY_BRANCH = "30000000-0000-0000-0000-0000000000b1"
SKY_TEAM = "30000000-0000-0000-0000-0000000000c1"
SKY_AGENT_ID = "10000000-0000-0000-0000-000000000008"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def key() -> str:
    return f"test-{uuid.uuid4()}"


def unique_email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@agency.example"


async def outbox(template: str, recipient: str) -> list[dict]:
    async with runtime().db.engine.connect() as conn:
        rows = (await conn.execute(text(
            "select payload from public.notifications_outbox where template = :t and recipient = :r "
            "order by created_at"), {"t": template, "r": recipient})).all()
    return [r.payload for r in rows]


async def emailed_link(email: str) -> str:
    """The one-time link from the newest email to `email`, as delivered (the outbox keeps no usable token)."""
    mailpit = os.environ.get("MAILPIT_URL", "http://127.0.0.1:54324")
    async with httpx.AsyncClient(timeout=10) as http:
        found = (await http.get(f"{mailpit}/api/v1/search", params={"query": f'to:"{email}"', "limit": 1})).json()
        assert found["messages"], f"no email delivered to {email}"
        message = (await http.get(f"{mailpit}/api/v1/message/{found['messages'][0]['ID']}")).json()
    match = re.search(r"https?://\S+token_hash=\S+", message["Text"])
    assert match, message["Text"]
    return match.group(0)


async def accept_invitation_session(publishable_key: str, email: str) -> str:
    """Follow the emailed link the way the console does: verify the one-time token, set a password."""
    query = parse_qs(urlparse(await emailed_link(email)).query)
    base = get_settings().supabase_url
    async with httpx.AsyncClient(timeout=10) as http:
        res = await http.post(f"{base}/auth/v1/verify", headers={"apikey": publishable_key},
                              json={"type": query["type"][0], "token_hash": query["token_hash"][0]})
        assert res.status_code == 200, res.text
        token = res.json()["access_token"]
        res = await http.put(f"{base}/auth/v1/user", headers={"apikey": publishable_key,
                                                              "Authorization": f"Bearer {token}"},
                             json={"password": "Password123!"})
        assert res.status_code == 200, res.text
    return token


def bearer(token: str, **extra: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", **extra}


def application(email: str, **overrides) -> dict:
    return {"partner_type": "agency", "legal_name": "Harbour Trips Ltd", "country": "GB", "currency": "GBP",
            "contact_name": "Hana Harbour", "contact_email": email, "address": {"line1": "2 Quay St"},
            **overrides}


# ----------------------------------------------------------------- public --
async def test_public_application_is_received_once(client, as_user):
    email = unique_email("apply")
    for _ in range(2):
        res = await client.post("/v1/partner-applications", json=application(email, message="We sell 200 tickets/mo"))
        assert res.status_code == 202 and res.json() == {"status": "received"}

    found = (await client.get("/v1/admin/partners", params={"q": email}, headers=as_user(B2B))).json()
    assert len(found) == 1, "a second application from the same contact is not duplicated"
    assert found[0]["status"] == "applied" and found[0]["partner_code"].startswith("AG")
    assert len(await outbox("partner_application_received", email)) == 1


async def test_application_validation_and_rate_limit(client):
    res = await client.post("/v1/partner-applications", json=application("not-an-email"))
    assert res.status_code == 422
    ident = f"test-{uuid.uuid4()}"
    await ratelimit.enforce("unit", ident, limit=2, window_seconds=60)
    await ratelimit.enforce("unit", ident, limit=2, window_seconds=60)
    with pytest.raises(TooManyRequests):
        await ratelimit.enforce("unit", ident, limit=2, window_seconds=60)


async def test_partner_endpoints_need_staff(client, as_user):
    for user in (SKY_OWNER, OPS):
        assert (await client.get("/v1/admin/partners", headers=as_user(user))).status_code == 403
    res = await client.post("/v1/admin/partners/" + SKYLINE + "/transitions", json={"action": "suspend",
                                                                                     "reason": "x"},
                            headers=as_user(SKY_OWNER))
    assert res.status_code == 403


# ------------------------------------------------------------- onboarding --
async def test_full_onboarding_flow(client, as_user, publishable_key):
    staff = as_user(B2B)
    owner_email = unique_email("owner")
    body = application(owner_email, legal_name="Onboard Travel Ltd", invite_owner=True)
    res = await client.post("/v1/admin/partners", json=body, headers=staff | {"Idempotency-Key": key()})
    assert res.status_code == 201, res.json()
    partner = res.json()
    pid = partner["id"]
    assert partner["status"] == "under_review"
    assert [(m["status"], m["roles"][0]["role_code"]) for m in partner["members"]] == [("invited", "partner_owner")]

    # Not ready: owner has not accepted, no documents, no agreement.
    res = await client.post(f"/v1/admin/partners/{pid}/transitions", json={"action": "activate"}, headers=staff)
    assert res.status_code == 409 and len(res.json()["problems"]) == 3

    # Owner follows the invitation link and accepts.
    owner = bearer(await accept_invitation_session(publishable_key, owner_email))
    mine = (await client.get("/v1/partner", headers=owner)).json()
    assert mine["membership_status"] == "invited" and mine["status"] == "under_review"
    accepted = (await client.post("/v1/partner/invitations/accept", headers=owner)).json()
    assert accepted["membership_status"] == "active" and accepted["can_manage_profile"] is True
    assert accepted["can_manage_organisation"] is False, "roles are not in force until the partner is active"
    assert "notes" not in accepted["profile"], "internal notes never reach the partner"

    # Onboarding: profile and documents are allowed while under review; organisation is not.
    res = await client.patch("/v1/partner/profile", headers=owner, json={
        "registration_number": "12345678", "address": {"line1": "5 Dock Rd", "city": "Bristol", "country": "GB"}})
    assert res.status_code == 200
    res = await client.post("/v1/partner/documents", headers=owner, data={"doc_type": "business_registration"},
                            files={"file": ("../../etc/reg cert.pdf", PDF, "application/pdf")})
    assert res.status_code == 201, res.json()
    doc = res.json()
    assert doc["file_name"] == "reg_cert.pdf" and doc["content_type"] == "application/pdf"
    assert doc["scan_status"] == "clean" and doc["scanned_at"]
    # A file carrying malware (here the EICAR test signature) is refused, never stored, and audited.
    infected = b"%PDF-1.4\n" + EICAR + b"\n%%EOF"
    res = await client.post("/v1/partner/documents", headers=owner, data={"doc_type": "other"},
                            files={"file": ("invoice.pdf", infected, "application/pdf")})
    assert res.status_code == 422 and res.json()["code"] == "infected_file"
    async with runtime().db.engine.connect() as conn:
        stored = (await conn.execute(text("select count(*) from public.partner_documents where partner_id = :p "
                                          "and file_name = 'invoice.pdf'"), {"p": pid})).scalar()
        blocked = (await conn.execute(text("select count(*) from public.audit_logs where resource_id = :p "
                                           "and action = 'partner.document_malware_blocked'"), {"p": pid})).scalar()
    assert (stored, blocked) == (0, 1)
    res = await client.post("/v1/partner/documents", headers=owner, data={"doc_type": "other"},
                            files={"file": ("evil.pdf", b"MZ\x90\x00not a pdf", "application/pdf")})
    assert res.status_code == 422, "content type comes from the bytes, not the client"
    res = await client.post("/v1/partner/branches", headers=owner, json={"name": "Bristol"})
    assert res.status_code == 403

    link = (await client.get(f"/v1/partner/documents/{doc['id']}/download", headers=owner)).json()
    async with httpx.AsyncClient(timeout=10) as http:
        assert (await http.get(link["url"])).content == PDF

    # Staff review and activate.
    res = await client.post(f"/v1/admin/partners/{pid}/documents/{doc['id']}/review", headers=staff,
                            json={"status": "approved"})
    assert res.status_code == 200 and res.json()["status"] == "approved"
    res = await client.patch(f"/v1/admin/partners/{pid}", headers=staff,
                             json={"agreement_reference": "AGR-T-1", "agreement_signed_at": "2026-12-01",
                                   "risk_rating": "medium", "notes": "met at trade fair"})
    assert res.status_code == 200
    res = await client.post(f"/v1/admin/partners/{pid}/transitions", json={"action": "activate"}, headers=staff)
    assert res.status_code == 200, res.json()
    detail = res.json()
    assert detail["status"] == "active" and all(s["done"] for s in detail["onboarding"])
    assert len(await outbox("partner_activated", owner_email)) == 1

    # Active: the owner's role is in force. Branches need enabling by staff first.
    res = await client.post("/v1/partner/branches", headers=owner, json={"name": "Bristol"})
    assert res.status_code == 422
    res = await client.put(f"/v1/admin/partners/{pid}/settings", headers=staff,
                           json={"branches_enabled": True, "teams_enabled": True})
    assert res.status_code == 200
    branch = (await client.post("/v1/partner/branches", headers=owner, json={"name": "Bristol", "code": "BRS"})).json()
    assert (await client.post("/v1/partner/branches", headers=owner, json={"name": "bristol"})).status_code == 409
    team = (await client.post(f"/v1/partner/branches/{branch['id']}/teams", headers=owner,
                              json={"name": "Corporate desk"})).json()["teams"][0]

    # Invite a team member and an agent.
    agent_email = unique_email("agent")
    res = await client.post("/v1/partner/invitations", headers=owner | {"Idempotency-Key": key()}, json={
        "email": agent_email, "full_name": "Ada Agent", "role_code": "team_manager", "scope_type": "team",
        "scope_id": team["id"]})
    assert res.status_code == 201, res.json()
    res = await client.post("/v1/partner/invitations", headers=owner | {"Idempotency-Key": key()}, json={
        "email": unique_email("x"), "full_name": "Wrong Role", "role_code": "corporate_approver"})
    assert res.status_code == 422, "corporate roles do not fit an agency"
    res = await client.post("/v1/partner/invitations", headers=owner | {"Idempotency-Key": key()}, json={
        "email": owner_email, "full_name": "Taken", "role_code": "travel_agent"})
    assert res.status_code == 409, "an existing member cannot be invited again"

    agent = bearer(await accept_invitation_session(publishable_key, agent_email))
    assert (await client.post("/v1/partner/invitations/accept", headers=agent)).status_code == 200
    me = (await client.get("/v1/me", headers=agent)).json()
    assert me["partner"]["id"] == pid and me["actor_type"] == "partner_user"
    assert {(p["permission_code"], p["scope_type"]) for p in me["permissions"]} >= {("bookings.create", "team")}
    assert (await client.get("/v1/partner/invitations", headers=agent)).status_code == 403
    res = await client.post("/v1/partner/invitations", headers=agent | {"Idempotency-Key": key()}, json={
        "email": unique_email("y"), "full_name": "Escalate", "role_code": "partner_admin"})
    assert res.status_code == 403

    # Deactivate: permissions vanish immediately, reactivate restores them.
    agent_id = me["id"]
    res = await client.post(f"/v1/partner/users/{agent_id}/deactivate", headers=owner)
    assert res.status_code == 200 and res.json()["status"] == "deactivated"
    assert (await client.get("/v1/me", headers=agent)).json()["permissions"] == []
    assert (await client.post(f"/v1/partner/users/{agent_id}/reactivate", headers=owner)).status_code == 200
    assert (await client.get("/v1/me", headers=agent)).json()["permissions"] != []
    owner_id = (await client.get("/v1/me", headers=owner)).json()["id"]
    assert (await client.post(f"/v1/partner/users/{owner_id}/deactivate", headers=owner)).status_code == 403

    # Suspension cuts every partner user off; reinstating restores them.
    res = await client.post(f"/v1/admin/partners/{pid}/transitions", json={"action": "suspend"}, headers=staff)
    assert res.status_code == 422, "a reason is required"
    res = await client.post(f"/v1/admin/partners/{pid}/transitions", headers=staff,
                            json={"action": "suspend", "reason": "unpaid invoices"})
    assert res.json()["status"] == "suspended"
    assert (await client.get("/v1/me", headers=owner)).json()["permissions"] == []
    assert (await client.post("/v1/partner/branches", headers=owner, json={"name": "Bath"})).status_code == 403
    assert (await client.get("/v1/partner", headers=owner)).json()["status"] == "suspended"
    res = await client.post(f"/v1/admin/partners/{pid}/transitions", headers=staff, json={"action": "reinstate"})
    assert res.json()["status"] == "active"
    assert (await client.post("/v1/partner/branches", headers=owner, json={"name": "Bath"})).status_code == 201

    # Audit trail covers the lifecycle.
    logs = (await client.get("/v1/admin/audit-logs", params={"resource_type": "partner", "resource_id": pid},
                             headers=as_user(ADMIN))).json()
    actions = {entry["action"] for entry in logs}
    assert {"partner.created", "partner.start_review", "partner.user_invited", "partner.invitation_accepted",
            "partner.document_uploaded", "partner.document_approved", "partner.activate", "partner.suspend",
            "partner.reinstate", "partner.branch_created"} <= actions


async def test_rejecting_an_application(client, as_user):
    email = unique_email("reject")
    await client.post("/v1/partner-applications", json=application(email))
    pid = (await client.get("/v1/admin/partners", params={"q": email}, headers=as_user(B2B))).json()[0]["id"]
    res = await client.post(f"/v1/admin/partners/{pid}/transitions", headers=as_user(B2B),
                            json={"action": "activate"})
    assert res.status_code == 409 and res.json()["code"] == "invalid_transition"
    res = await client.post(f"/v1/admin/partners/{pid}/transitions", headers=as_user(B2B),
                            json={"action": "reject", "reason": "Outside our launch market"})
    assert res.json()["status"] == "rejected"
    assert (await outbox("partner_rejected", email))[0]["reason"] == "Outside our launch market"


# --------------------------------------------------------- seeded partner --
async def test_partner_isolation(client, as_user):
    mine = (await client.get("/v1/partner", headers=as_user(SKY_OWNER))).json()
    assert mine["id"] == SKYLINE and mine["partner_code"] == "AG10000"
    users = (await client.get("/v1/partner/users", headers=as_user(SKY_OWNER))).json()
    assert {u["email"] for u in users} >= {SKY_OWNER, SKY_AGENT, SKY_BRANCH_MGR}

    other = (await client.get("/v1/admin/partners", params={"q": "Bluebird"}, headers=as_user(B2B))).json()[0]
    res = await client.get(f"/v1/admin/partners/{other['id']}", headers=as_user(SKY_OWNER))
    assert res.status_code == 403
    assert (await client.get("/v1/partner", headers=as_user("customer@flyzenia.local"))).status_code == 403
    assert (await client.get("/v1/partner/users", headers=as_user(SKY_AGENT))).status_code == 403


async def test_branch_manager_scope(client, as_user):
    me = (await client.get("/v1/me", headers=as_user(SKY_BRANCH_MGR))).json()
    scopes = {(p["scope_type"], p["scope_id"]) for p in me["permissions"]}
    assert scopes == {("branch", SKY_BRANCH)}
    # Branch managers cannot run the partner's organisation.
    res = await client.post("/v1/partner/branches", headers=as_user(SKY_BRANCH_MGR), json={"name": "Leeds"})
    assert res.status_code == 403


async def test_role_assignment_respects_partner_rules(client, as_user):
    staff = as_user(B2B)

    async def assign(headers, **body):
        return await client.post("/v1/admin/role-assignments", json=body, headers=headers | {"Idempotency-Key": key()})

    res = await assign(staff, user_id=SKY_AGENT_ID, role_code="corporate_approver", scope_type="partner",
                       scope_id=SKYLINE)
    assert res.status_code == 422, "role must fit the partner type"
    res = await assign(staff, user_id="10000000-0000-0000-0000-000000000003", role_code="travel_agent",
                       scope_type="partner", scope_id=SKYLINE)
    assert res.status_code == 422, "target must be a member of the partner"
    res = await assign(as_user(SKY_AGENT), user_id=SKY_AGENT_ID, role_code="team_manager", scope_type="team",
                       scope_id=SKY_TEAM)
    assert res.status_code == 403, "agents cannot assign roles"
    res = await assign(staff, user_id=SKY_AGENT_ID, role_code="team_manager", scope_type="team", scope_id=SKY_TEAM)
    assert res.status_code == 201, res.json()
    assert (await client.delete(f"/v1/admin/role-assignments/{res.json()['id']}", headers=staff)).status_code == 200


async def test_hierarchy_needs_enabling(client, as_user):
    staff = as_user(B2B)
    child = (await client.post("/v1/admin/partners", headers=staff | {"Idempotency-Key": key()},
                               json=application(unique_email("child"), legal_name="Sub Agent Ltd",
                                                invite_owner=False))).json()
    res = await client.post(f"/v1/admin/partners/{SKYLINE}/relationships", headers=staff,
                            json={"child_partner_id": child["id"], "relationship_type": "sub_agent"})
    assert res.status_code == 422
    # Two fresh agencies with hierarchy enabled: A -> B works, B -> A would be a loop.
    a, b = [(await client.post("/v1/admin/partners", headers=staff | {"Idempotency-Key": key()},
                               json=application(unique_email(n), legal_name=f"Agency {n}", invite_owner=False))).json()
            for n in ("A", "B")]
    for p in (a, b):
        await client.put(f"/v1/admin/partners/{p['id']}/settings", headers=staff, json={"hierarchy_enabled": True})
    res = await client.post(f"/v1/admin/partners/{a['id']}/relationships", headers=staff,
                            json={"child_partner_id": b["id"], "relationship_type": "sub_agent"})
    assert res.status_code == 201, res.json()
    res = await client.post(f"/v1/admin/partners/{b['id']}/relationships", headers=staff,
                            json={"child_partner_id": a["id"], "relationship_type": "sub_agent"})
    assert res.status_code == 409
    res = await client.post(f"/v1/admin/partners/{a['id']}/relationships", headers=staff,
                            json={"child_partner_id": b["id"], "relationship_type": "corporate_client"})
    assert res.status_code == 422, "a corporate client must be a corporate partner"
    assert (await client.get(f"/v1/admin/partners/{b['id']}", headers=staff)).json()["parent_partner_id"] == a["id"]



async def test_outbox_keeps_no_one_time_link_after_delivery():
    """Runs after the onboarding flow: its invitations were delivered, and only the email carries the link."""
    async with runtime().db.engine.connect() as conn:
        rows = (await conn.execute(text(
            """select recipient, payload->>'link' as link from public.notifications_outbox
               where template in ('partner_invitation', 'tenant_invitation', 'staff_invitation') and status = 'sent'
               order by created_at desc limit 20"""))).all()
    assert rows
    assert all(r.link == "[one-time link removed after delivery]" for r in rows)
    assert "token_hash=" in await emailed_link(rows[0].recipient)


async def test_partner_role_editor(client, as_user):
    owner, agent_email = as_user(SKY_OWNER), SKY_AGENT
    users = (await client.get("/v1/partner/users", headers=owner)).json()
    agent = next(u for u in users if u["email"] == agent_email)
    me = next(u for u in users if u["email"] == SKY_OWNER)
    base = f"/v1/partner/users/{agent['user_id']}/roles"

    res = await client.post(base, headers=owner, json={"role_code": "partner_admin"})
    assert res.status_code == 200, res.json()
    granted = next(r for r in res.json()["roles"] if r["role_code"] == "partner_admin")
    assert granted["scope_type"] == "partner"
    # Roles must fit the partner type, and the owner cannot hand out permissions they lack.
    assert (await client.post(base, headers=owner, json={"role_code": "corporate_approver"})).status_code == 422
    res = await client.post(base, headers=owner, json={"role_code": "partner_finance_user"})
    assert res.status_code == 403 and "payments.read" in res.json()["missing_permissions"]
    # Not one's own roles; not another partner's users; agents cannot edit roles.
    assert (await client.post(f"/v1/partner/users/{me['user_id']}/roles", headers=owner,
                              json={"role_code": "travel_agent"})).status_code == 403
    assert (await client.post(base, headers=as_user(agent_email), json={"role_code": "travel_agent"})).status_code == 403

    res = await client.delete(f"{base}/{granted['assignment_id']}", headers=owner)
    assert res.status_code == 200 and all(r["role_code"] != "partner_admin" for r in res.json()["roles"])
    assert (await client.delete(f"{base}/{granted['assignment_id']}", headers=owner)).status_code == 404

    # The last active owner keeps the role.
    own = next(r for r in me["roles"] if r["role_code"] == "partner_owner")
    async with runtime().db.unit_of_work(None) as uow:
        with pytest.raises(Conflict):
            await _keep_a_partner_owner(uow, own["scope_id"], excluding=me["user_id"])


async def customer_session(publishable_key: str, email: str) -> str:
    """A customer who signed up on the storefront (password sign-in, never invited)."""
    async with httpx.AsyncClient(timeout=10) as http:
        res = await http.post(f"{get_settings().supabase_url}/auth/v1/signup", headers={"apikey": publishable_key},
                              json={"email": email, "password": "Password123!"})
        assert res.status_code == 200, res.text
        return res.json()["access_token"]


async def fresh_session(publishable_key: str, email: str) -> str:
    async with httpx.AsyncClient(timeout=10) as http:
        res = await http.post(f"{get_settings().supabase_url}/auth/v1/token?grant_type=password",
                              headers={"apikey": publishable_key}, json={"email": email, "password": "Password123!"})
        assert res.status_code == 200, res.text
        return res.json()["access_token"]


async def test_inviting_an_existing_customer_links_on_acceptance(client, as_user, publishable_key):
    owner = as_user(SKY_OWNER)
    email = unique_email("shopper")
    token = await customer_session(publishable_key, email)
    me = (await client.get("/v1/me", headers=bearer(token))).json()
    assert me["actor_type"] == "customer"

    invite = {"email": email, "full_name": "Sam Shopper", "role_code": "travel_agent"}
    res = await client.post("/v1/partner/invitations", headers=owner | {"Idempotency-Key": key()}, json=invite)
    assert res.status_code == 201, res.json()
    assert res.json()["existing_account"] is True and res.json()["status"] == "pending"
    # They are told to sign in with their own password: no one-time link, password untouched.
    [payload] = await outbox("partner_invitation_existing", email)
    assert payload["link"].endswith("/join") and "token" not in payload["link"]
    # Nothing changes until they accept; the pending membership grants nothing.
    assert (await client.get("/v1/me", headers=bearer(token))).json()["actor_type"] == "customer"
    assert (await client.get("/v1/partner/users", headers=bearer(token))).status_code == 403
    pending = (await client.get("/v1/partner", headers=bearer(token))).json()
    assert pending["membership_status"] == "invited"

    # Declining leaves the customer exactly as they were and frees the email for another invitation.
    assert (await client.post("/v1/partner/invitations/decline", headers=bearer(token))).status_code == 204
    assert (await client.get("/v1/partner", headers=bearer(token))).status_code == 403
    assert (await client.get("/v1/me", headers=bearer(token))).json()["actor_type"] == "customer"
    assert (await client.post("/v1/partner/invitations/decline", headers=bearer(token))).status_code == 403

    res = await client.post("/v1/partner/invitations", headers=owner | {"Idempotency-Key": key()}, json=invite)
    assert res.status_code == 201, res.json()
    assert (await client.post(f"/v1/partner/invitations/{res.json()['id']}/resend",
                              headers=owner)).status_code == 200
    assert len(await outbox("partner_invitation_existing", email)) == 3

    res = await client.post("/v1/partner/invitations/accept", headers=bearer(token))
    assert res.status_code == 200, res.json()
    me = (await client.get("/v1/me", headers=bearer(await fresh_session(publishable_key, email)))).json()
    assert me["actor_type"] == "partner_user" and me["partner_id"] == SKYLINE
    users = (await client.get("/v1/partner/users", headers=owner)).json()
    assert next(u for u in users if u["email"] == email)["status"] == "active"

    # An existing partner member still cannot be invited.
    res = await client.post("/v1/partner/invitations", headers=owner | {"Idempotency-Key": key()}, json=invite)
    assert res.status_code == 409
