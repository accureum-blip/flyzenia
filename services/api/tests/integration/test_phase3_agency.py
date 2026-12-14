"""Phase 3: agent desk — B2B search, customers, quotes, bookings, visibility (blueprint §4.2, §8.2, §9.2)."""

import contextlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app.core.runtime import runtime

pytestmark = pytest.mark.integration

B2B = "b2b@flyzenia.local"
SKY_OWNER = "owner@skyline.local"
SKY_AGENT = "agent@skyline.local"
SKY_BRANCH_MGR = "branchmgr@skyline.local"
CUSTOMER = "customer@flyzenia.local"
SKYLINE = "30000000-0000-0000-0000-000000000001"
DEPART = (datetime.now(UTC).date() + timedelta(days=60)).isoformat()
ADULT = {"passenger_type": "adult", "given_name": "Grace", "family_name": "Hopper", "date_of_birth": "1980-01-02",
         "gender": "female", "document_type": "passport", "document_number": "P9876543",
         "document_expiry": "2034-05-01", "document_country": "US", "nationality": "US"}
SKY_SETTINGS = {"branches_enabled": True, "teams_enabled": True, "payment_methods": ["customer_payment", "wallet", "credit"]}


def key() -> str:
    return f"test-{uuid.uuid4()}"


async def search(client, headers, **criteria):
    body = {"origin": "LHR", "destination": "DXB", "departure_date": DEPART, "adults": 1, **criteria}
    res = await client.post("/v1/flights/search", json=body, headers=headers)
    assert res.status_code == 200, res.json()
    return res.json()


def saver(offers):
    return next(o for o in offers if o["fare"]["brand"] == "Saver")


async def new_customer(client, headers, name="Hopper Consulting"):
    res = await client.post("/v1/partner/customers", headers=headers | {"Idempotency-Key": key()},
                            json={"customer_type": "company", "full_name": name,
                                  "email": "travel@hopper.example", "phone": "+1 555 0100"})
    assert res.status_code == 201, res.json()
    return res.json()


async def book(client, headers, body):
    return await client.post("/v1/partner/bookings", headers=headers | {"Idempotency-Key": key()}, json=body)


async def pay(client, headers, booking_id, token="tok_visa"):
    return await client.post(f"/v1/bookings/{booking_id}/payments", json={"payment_token": token},
                             headers=headers | {"Idempotency-Key": key()})


@contextlib.asynccontextmanager
async def skyline_settings(client, as_user, **overrides):
    """Temporarily change Skyline's settings (restored afterwards)."""
    staff = as_user(B2B)
    res = await client.put(f"/v1/admin/partners/{SKYLINE}/settings", headers=staff, json=SKY_SETTINGS | overrides)
    assert res.status_code == 200, res.json()
    try:
        yield
    finally:
        await client.put(f"/v1/admin/partners/{SKYLINE}/settings", headers=staff, json=SKY_SETTINGS)


# ------------------------------------------------------------------ search --
async def test_partner_search_is_b2b_in_partner_currency(client, as_user):
    result = await search(client, as_user(SKY_AGENT))
    assert result["currency"] == "GBP" and result["offers"]
    assert all(o["price"]["currency"] == "GBP" for o in result["offers"])
    async with runtime().db.engine.connect() as conn:
        channel = (await conn.execute(text(
            "select sales_channel::text from public.search_requests where id = :id"),
            {"id": result["search_id"]})).scalar_one()
    assert channel == "b2b"


async def test_partner_offers_are_not_usable_by_others(client, as_user):
    offer = saver((await search(client, as_user(SKY_AGENT)))["offers"])
    # A B2C customer cannot price or book a partner's offer.
    assert (await client.get(f"/v1/flights/offers/{offer['id']}", headers=as_user(CUSTOMER))).status_code == 404
    # Partner users must use the agent desk, not the consumer booking endpoint.
    res = await client.post("/v1/bookings", headers=as_user(SKY_AGENT) | {"Idempotency-Key": key()}, json={
        "offer_id": offer["id"], "expected_total": offer["price"]["total_amount"], "passengers": [ADULT],
        "contact": {"email": "x@example.com"}})
    assert res.status_code == 403


# ---------------------------------------------------- customers & bookings --
async def test_agent_books_for_customer_with_attribution_and_visibility(client, as_user):
    agent, owner, branch_mgr = as_user(SKY_AGENT), as_user(SKY_OWNER), as_user(SKY_BRANCH_MGR)
    customer = await new_customer(client, agent)
    res = await client.post(f"/v1/partner/customers/{customer['id']}/travellers", headers=agent, json={
        k: v for k, v in ADULT.items() if k != "passenger_type"})
    assert res.status_code == 201
    saved = res.json()["travellers"][0]
    assert saved["document_number_masked"] == "•••• 6543" and "document_number" not in saved

    offer = saver((await search(client, agent, adults=2))["offers"])
    second = ADULT | {"given_name": "Alan", "family_name": "Turing", "date_of_birth": "1975-06-23",
                      "document_number": "P1112223", "gender": "male"}
    res = await book(client, agent, {
        "offer_id": offer["id"], "customer_id": customer["id"], "expected_total": offer["price"]["total_amount"],
        "passengers": [{"traveller_id": saved["id"], "passenger_type": "adult"}, second], "save_travellers": True})
    assert res.status_code == 201, res.json()
    booking = res.json()
    assert booking["sales_channel"] == "b2b" and booking["currency"] == "GBP"
    assert booking["customer_name"] == "Hopper Consulting" and booking["booked_by_name"] == "Sky Agent"
    assert (booking["branch_name"], booking["team_name"]) == ("London HQ", "Leisure")
    assert booking["contact_email"] == "travel@hopper.example", "contact defaults to the customer"
    assert booking["passengers"][0]["document_number_masked"] == "•••• 6543", "saved passport was used"
    assert booking["commercial"] is None, "partners never see supplier cost or platform markup"
    detail = (await client.get(f"/v1/partner/customers/{customer['id']}", headers=agent)).json()
    assert len(detail["travellers"]) == 2 and detail["bookings"][0]["id"] == booking["id"]

    # The agent who made it pays; fulfilment runs inline in tests.
    assert (await pay(client, agent, booking["id"])).status_code == 200
    booking = (await client.get(f"/v1/bookings/{booking['id']}", headers=agent)).json()
    assert booking["status"] == "ticketed", booking["history"]

    # Visibility follows the organisation.
    for who in (agent, owner, branch_mgr):
        ids = [b["id"] for b in (await client.get("/v1/partner/bookings", headers=who)).json()]
        assert booking["id"] in ids
    assert (await client.get(f"/v1/bookings/{booking['id']}", headers=as_user(CUSTOMER))).status_code == 404
    assert (await client.get(f"/v1/bookings/{booking['id']}", headers=as_user(SKY_OWNER))).status_code == 200
    labels = {u: (await client.get("/v1/partner/dashboard", headers=as_user(u))).json()["scope_label"]
              for u in (SKY_AGENT, SKY_BRANCH_MGR, SKY_OWNER)}
    assert labels == {SKY_AGENT: "Your own bookings", SKY_BRANCH_MGR: "Your branch",
                      SKY_OWNER: "All of Skyline Travel"}

    # Servicing: itinerary resend; agents cannot cancel, the branch manager can.
    res = await client.post(f"/v1/partner/bookings/{booking['id']}/send-itinerary", headers=agent, json={})
    assert res.status_code == 200
    cancel = {"reason": "client changed plans"}
    res = await client.post(f"/v1/bookings/{booking['id']}/cancel", json=cancel,
                            headers=agent | {"Idempotency-Key": key()})
    assert res.status_code == 403
    res = await client.post(f"/v1/bookings/{booking['id']}/cancel", json=cancel,
                            headers=branch_mgr | {"Idempotency-Key": key()})
    assert res.status_code == 200, res.json()
    assert (await client.get(f"/v1/bookings/{booking['id']}", headers=agent)).json()["status"] == "cancelled"


async def test_agents_only_see_their_own_bookings(client, as_user, sign_in):
    """A second agent at the same partner does not see the first agent's bookings."""
    owner = as_user(SKY_OWNER)
    email = f"agent2-{uuid.uuid4().hex[:8]}@agency.example"
    res = await client.post("/v1/partner/invitations", headers=owner | {"Idempotency-Key": key()},
                            json={"email": email, "full_name": "Second Agent", "role_code": "travel_agent"})
    assert res.status_code == 201, res.json()
    user_id = res.json()["user_id"]
    async with runtime().db.engine.begin() as conn:  # accept + set a password directly (invite flow is tested in phase 2)
        await conn.execute(text("update public.b2b_partner_users set status = 'active' where user_id = :u"),
                           {"u": user_id})
        await conn.execute(text("update auth.users set encrypted_password = extensions.crypt('Password123!', "
                                "extensions.gen_salt('bf')), email_confirmed_at = now() where id = :u"), {"u": user_id})
    agent2 = {"Authorization": f"Bearer {sign_in(email)}"}
    mine = [b["id"] for b in (await client.get("/v1/partner/bookings", headers=as_user(SKY_AGENT))).json()]
    theirs = [b["id"] for b in (await client.get("/v1/partner/bookings", headers=agent2)).json()]
    assert mine and not set(mine) & set(theirs)
    # Customers are shared across the partner.
    names = {c["full_name"] for c in (await client.get("/v1/partner/customers", headers=agent2,
                                                         params={"q": "Hopper"})).json()}
    assert "Hopper Consulting" in names


async def test_price_change_and_passenger_mismatch(client, as_user):
    agent = as_user(SKY_AGENT)
    customer = await new_customer(client, agent, "Price Check Ltd")
    offer = saver((await search(client, agent, destination="DRF"))["offers"])  # DRF: +7% on re-pricing
    res = await book(client, agent, {"offer_id": offer["id"], "customer_id": customer["id"],
                                     "expected_total": offer["price"]["total_amount"], "passengers": [ADULT]})
    assert res.status_code == 409 and res.json()["code"] == "price_changed"
    offer = saver((await search(client, agent))["offers"])
    child = ADULT | {"passenger_type": "child", "date_of_birth": "2018-03-03"}
    res = await book(client, agent, {"offer_id": offer["id"], "customer_id": customer["id"],
                                     "expected_total": offer["price"]["total_amount"], "passengers": [child]})
    assert res.status_code == 422


# ----------------------------------------------------------------- quotes --
async def test_quote_send_and_book_after_offer_expired(client, as_user):
    agent = as_user(SKY_AGENT)
    customer = await new_customer(client, agent, "Quote Customer")
    offer = saver((await search(client, agent, return_date=(datetime.now(UTC).date()
                                                             + timedelta(days=67)).isoformat()))["offers"])
    res = await client.post("/v1/partner/quotes", headers=agent | {"Idempotency-Key": key()}, json={
        "offer_id": offer["id"], "customer_id": customer["id"], "notes": "Includes 1 checked bag", "valid_hours": 24})
    assert res.status_code == 201, res.json()
    quote = res.json()
    assert quote["reference"].startswith("QT") and quote["status"] == "open" and quote["route"] == "LHR→DXB→LHR"

    sent = (await client.post(f"/v1/partner/quotes/{quote['id']}/send", headers=agent, json={})).json()
    assert sent["status"] == "sent" and sent["sent_to"] == "travel@hopper.example"
    async with runtime().db.engine.connect() as conn:
        body = (await conn.execute(text(
            "select payload ->> 'itinerary' from public.notifications_outbox where template = 'quote_sent' "
            "and payload ->> 'reference' = :r"), {"r": quote["reference"]})).scalar_one()
    assert "LHR" in body and "DXB" in body

    # The cached offer has gone: booking the quote searches again for the same flights and fare.
    await runtime().redis.delete(f"offer:{offer['id']}")
    res = await book(client, agent, {"quote_id": quote["id"], "expected_total": quote["total_amount"],
                                     "passengers": [ADULT]})
    assert res.status_code == 201, res.json()
    booking = res.json()
    assert booking["quote_id"] == quote["id"] and booking["customer_name"] == "Quote Customer"
    assert [i["segments"][0]["flight_number"] for i in booking["items"]] == \
        [j["segments"][0]["flight_number"] for j in quote["offer"]["journeys"]]
    after = (await client.get(f"/v1/partner/quotes/{quote['id']}", headers=agent)).json()
    assert after["status"] == "booked" and after["booking_id"] == booking["id"] and not after["can_book"]
    res = await book(client, agent, {"quote_id": quote["id"], "expected_total": quote["total_amount"],
                                     "passengers": [ADULT]})
    assert res.status_code == 409 and res.json()["code"] == "quote_not_bookable"
    # Other partners' users and B2C users cannot see the quote.
    assert (await client.get(f"/v1/partner/quotes/{quote['id']}", headers=as_user(CUSTOMER))).status_code == 403


# ----------------------------------------------------- account controls --
async def test_partner_limits_and_payment_methods(client, as_user):
    agent = as_user(SKY_AGENT)
    customer = await new_customer(client, agent, "Limits Ltd")
    async with skyline_settings(client, as_user, max_booking_amount="10"):
        offer = saver((await search(client, agent))["offers"])
        res = await book(client, agent, {"offer_id": offer["id"], "customer_id": customer["id"],
                                         "expected_total": offer["price"]["total_amount"], "passengers": [ADULT]})
        assert res.status_code == 422 and res.json()["code"] == "booking_limit"

    offer = saver((await search(client, agent))["offers"])
    res = await book(client, agent, {"offer_id": offer["id"], "customer_id": customer["id"],
                                     "expected_total": offer["price"]["total_amount"], "passengers": [ADULT]})
    assert res.status_code == 201
    async with skyline_settings(client, as_user, payment_methods=["wallet"]):
        res = await pay(client, agent, res.json()["id"])
        assert res.status_code == 422 and res.json()["code"] == "payment_method_not_allowed"


async def test_mfa_requirement_and_suspension_block_the_desk(client, as_user):
    agent = as_user(SKY_AGENT)
    async with skyline_settings(client, as_user, require_mfa=True):
        res = await client.post("/v1/flights/search", headers=agent,
                                json={"origin": "LHR", "destination": "DXB", "departure_date": DEPART})
        assert res.status_code == 403 and res.json()["code"] == "mfa_required"
        assert (await client.get("/v1/partner/customers", headers=agent)).json()["code"] == "mfa_required"
        me = (await client.get("/v1/me", headers=agent)).json()  # /v1/me stays open so the console can explain
        assert me["partner"]["require_mfa"] is True
    assert (await client.get("/v1/me", headers=agent)).json()["partner"]["require_mfa"] is False

    staff = as_user(B2B)
    res = await client.post(f"/v1/admin/partners/{SKYLINE}/transitions", headers=staff,
                            json={"action": "suspend", "reason": "phase 3 test"})
    assert res.status_code == 200
    try:
        res = await client.post("/v1/flights/search", headers=agent,
                                json={"origin": "LHR", "destination": "DXB", "departure_date": DEPART})
        assert res.status_code == 403 and res.json()["code"] == "partner_inactive"
    finally:
        await client.post(f"/v1/admin/partners/{SKYLINE}/transitions", headers=staff, json={"action": "reinstate"})
    assert (await client.get("/v1/partner/dashboard", headers=agent)).status_code == 200


# --------------------------------------------------- re-quote, amendments --
async def test_quote_price_refresh_emails_the_customer(client, as_user):
    agent = as_user(SKY_AGENT)
    customer = await new_customer(client, agent, "Requote Ltd")
    offer = saver((await search(client, agent))["offers"])
    quote = (await client.post("/v1/partner/quotes", headers=agent | {"Idempotency-Key": key()},
                               json={"offer_id": offer["id"], "customer_id": customer["id"]})).json()
    current = quote["total_amount"]
    # Unchanged and unsent: nothing to tell anyone.
    res = await client.post(f"/v1/partner/quotes/{quote['id']}/reprice", headers=agent, json={})
    assert res.status_code == 200, res.json()
    assert res.json()["repriced_at"] and res.json()["previous_total_amount"] is None

    await client.post(f"/v1/partner/quotes/{quote['id']}/send", headers=agent, json={})
    async with runtime().db.engine.begin() as conn:   # the quoted price is older than what the airline asks now
        await conn.execute(text("update public.quotes set total_amount = total_amount - 25 where id = :id"),
                           {"id": quote["id"]})
    res = await client.post(f"/v1/partner/quotes/{quote['id']}/reprice", headers=agent, json={})
    assert res.status_code == 200, res.json()
    q = res.json()
    assert q["total_amount"] == current and float(q["previous_total_amount"]) == float(current) - 25
    async with runtime().db.engine.connect() as conn:
        mails = (await conn.execute(text(
            "select recipient, payload from public.notifications_outbox where template = 'quote_updated' "
            "and payload ->> 'reference' = :r"), {"r": quote["reference"]})).all()
    assert [m.recipient for m in mails] == ["travel@hopper.example"]
    assert mails[0].payload["total"] == current

    # Same price again: no second email; a withdrawn quote cannot be refreshed.
    await client.post(f"/v1/partner/quotes/{quote['id']}/reprice", headers=agent, json={})
    async with runtime().db.engine.connect() as conn:
        n = (await conn.execute(text("select count(*) from public.notifications_outbox where template = "
                                     "'quote_updated' and payload ->> 'reference' = :r"),
                                {"r": quote["reference"]})).scalar_one()
    assert n == 1
    await client.post(f"/v1/partner/quotes/{quote['id']}/cancel", headers=agent)
    res = await client.post(f"/v1/partner/quotes/{quote['id']}/reprice", headers=agent, json={})
    assert res.status_code == 409


async def test_amendment_request_and_staff_partner_view(client, as_user):
    agent, staff = as_user(SKY_AGENT), as_user(B2B)
    customer = await new_customer(client, agent, "Amend Me Ltd")
    offer = saver((await search(client, agent))["offers"])
    booking = (await book(client, agent, {"offer_id": offer["id"], "customer_id": customer["id"],
                                          "expected_total": offer["price"]["total_amount"],
                                          "passengers": [ADULT]})).json()
    ticket = {"subject": "Passenger name misspelt", "booking_reference": booking["reference"],
              "message": "Please correct the surname.",
              "amendment": {"kind": "name_correction", "passenger_sequence": 1, "given_name": "Grace",
                            "family_name": "Hoppers"}}
    res = await client.post("/v1/support/tickets", headers=agent, json=ticket)
    assert res.status_code == 422 and res.json()["code"] == "amendment_booking", "not booked yet"
    assert (await pay(client, agent, booking["id"])).status_code == 200

    res = await client.post("/v1/support/tickets", headers=agent,
                            json=ticket | {"amendment": ticket["amendment"] | {"passenger_sequence": 3}})
    assert res.status_code == 422 and res.json()["code"] == "amendment_passenger"
    res = await client.post("/v1/support/tickets", headers=agent,
                            json=ticket | {"amendment": {"kind": "date_change", "journey": 1}})
    assert res.status_code == 422, "a date change needs the new date"
    res = await client.post("/v1/support/tickets", headers=agent, json=ticket)
    assert res.status_code == 201, res.json()
    t = res.json()
    assert t["category"] == "booking_change" and t["amendment"]["previous_name"] == "Grace Hopper"
    assert "Grace Hopper → Grace Hoppers" in t["messages"][0]["body"]
    new_date = (datetime.now(UTC).date() + timedelta(days=75)).isoformat()
    res = await client.post("/v1/support/tickets", headers=agent, json={
        "subject": "Move the flight", "booking_reference": booking["reference"], "message": "Client asked.",
        "amendment": {"kind": "date_change", "journey": 1, "new_date": new_date, "flexible_days": 2}})
    assert res.status_code == 201 and res.json()["amendment"]["new_date"] == new_date

    # Staff see the partner's desk without signing in as them; partners cannot use the staff view.
    res = await client.get(f"/v1/admin/partners/{SKYLINE}/activity", headers=staff)
    assert res.status_code == 200, res.json()
    view = res.json()
    assert view["partner_type"] == "agency" and booking["id"] in [b["id"] for b in view["bookings"]]
    assert customer["id"] in [c["id"] for c in view["customers"]] and view["counts"]["open_tickets"] >= 2
    assert (await client.get(f"/v1/admin/partners/{SKYLINE}/activity", headers=agent)).status_code == 403
    res = await client.get(f"/v1/admin/partners/{SKYLINE}/corporate", headers=staff)
    assert res.status_code == 422 and res.json()["code"] == "not_corporate"
