"""Phase 4: B2B commercials — pricing profiles, agency markup, wallet, credit, earnings, reconciliation
(blueprint §8.2, §9.4, §10).

Seed: Skyline is on the "Agency Standard" profile (3 % markup, 1 % negotiated discount, 1.5 % commission),
has its own 15 GBP per passenger service charge, a 5,000 GBP credit line, and may pay by wallet or credit.
Balances carry over between tests, so assertions use differences.
"""

import contextlib
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from tests.integration.test_phase3_agency import (
    ADULT,
    SKY_AGENT,
    SKY_OWNER,
    SKY_SETTINGS,
    SKYLINE,
    book,
    key,
    new_customer,
    saver,
    search,
)

pytestmark = pytest.mark.integration

FINANCE = "finance@flyzenia.local"
SKY_FINANCE = "finance@skyline.local"
B2B = "b2b@flyzenia.local"
SEED_PROFILE = "50000000-0000-0000-0000-000000000001"
D = Decimal


@pytest.fixture(autouse=True)
async def seeded_settings(client, as_user):
    """Skyline as seeded: wallet and credit allowed (other tests change settings temporarily)."""
    res = await client.put(f"/v1/admin/partners/{SKYLINE}/settings", headers=as_user(B2B), json=SKY_SETTINGS)
    assert res.status_code == 200, res.json()


async def funds(client, headers) -> dict:
    res = await client.get("/v1/partner/funds", headers=headers)
    assert res.status_code == 200, res.json()
    return res.json()


async def staff_funds(client, as_user) -> dict:
    return (await client.get(f"/v1/admin/partners/{SKYLINE}/funds", headers=as_user(FINANCE))).json()


async def top_up(client, headers, amount, token="tok_visa"):
    return await client.post("/v1/partner/wallet/top-ups", headers=headers | {"Idempotency-Key": key()},
                             json={"amount": str(amount), "payment_token": token})


async def adjust(client, as_user, amount, reason="test correction"):
    res = await client.post(f"/v1/admin/partners/{SKYLINE}/wallet/adjustments",
                            headers=as_user(FINANCE) | {"Idempotency-Key": key()},
                            json={"amount": str(amount), "reason": reason})
    assert res.status_code == 201, res.json()
    return res.json()


async def roomy_limit(client, as_user) -> Decimal:
    """Credit bookings across the suite (and earlier runs on the same database) add up on Skyline's account: a fixed
    limit runs out. Room for another 5,000 above what is already used or held."""
    funds = (await client.get(f"/v1/admin/partners/{SKYLINE}/funds", headers=as_user(FINANCE))).json()["credit"]
    return (Decimal(funds["used"]) + Decimal(funds["held"]) + Decimal(5000)).quantize(Decimal("0.01"))


async def set_credit(client, as_user, limit=None, status="active"):
    limit = await roomy_limit(client, as_user) if limit is None else limit
    res = await client.put(f"/v1/admin/partners/{SKYLINE}/credit", headers=as_user(FINANCE),
                           json={"credit_limit": str(limit), "status": status, "payment_terms_days": 30})
    assert res.status_code == 200, res.json()
    return res.json()


async def pay(client, headers, booking_id, method):
    body = {"method": method} | ({"payment_token": "tok_visa"} if method == "card" else {})
    return await client.post(f"/v1/bookings/{booking_id}/payments", json=body,
                             headers=headers | {"Idempotency-Key": key()})


async def new_booking(client, agent, adults=1, name="Funds Test Ltd"):
    customer = await new_customer(client, agent, name)
    offer = saver((await search(client, agent, adults=adults))["offers"])
    passengers = [ADULT | {"given_name": "Pax" + "abcdefgh"[i], "document_number": f"P{i}000000"} for i in range(adults)]
    res = await book(client, agent, {"offer_id": offer["id"], "customer_id": customer["id"],
                                     "expected_total": offer["price"]["total_amount"], "passengers": passengers})
    assert res.status_code == 201, str(res.json())
    return res.json()


async def get_booking(client, headers, booking_id):
    return (await client.get(f"/v1/bookings/{booking_id}", headers=headers)).json()


async def cancel(client, as_user, booking_id):
    res = await client.post(f"/v1/bookings/{booking_id}/cancel", json={"reason": "client changed plans"},
                            headers=as_user(SKY_OWNER) | {"Idempotency-Key": key()})
    assert res.status_code == 200, res.json()
    return await get_booking(client, as_user(SKY_OWNER), booking_id)


async def payable(client, as_user) -> Decimal:
    return D((await client.get(f"/v1/admin/partners/{SKYLINE}/earnings", headers=as_user(FINANCE))).json()["payable"])


async def pay_out(client, as_user):
    return await client.post(f"/v1/admin/partners/{SKYLINE}/earnings/payouts",
                             headers=as_user(FINANCE) | {"Idempotency-Key": key()})


async def reconcile(client, as_user) -> dict:
    res = await client.post("/v1/admin/reconciliation/runs", headers=as_user(FINANCE))
    assert res.status_code == 201, res.json()
    return res.json()


@contextlib.asynccontextmanager
async def wallet_available(client, as_user, target: Decimal):
    """Temporarily bring the wallet's available funds to `target` with finance adjustments."""
    available = D((await staff_funds(client, as_user))["wallet"]["available"])
    delta = target - available
    if delta:
        await adjust(client, as_user, delta, "test: set available funds")
    try:
        yield
    finally:
        if delta:
            await adjust(client, as_user, -delta, "test: restore available funds")


# ------------------------------------------------------------------ pricing --
async def test_partner_prices_show_net_agency_markup_and_commission(client, as_user):
    offer = saver((await search(client, as_user(SKY_AGENT), adults=2))["offers"])
    price, partner = offer["price"], offer["price"]["partner"]
    assert partner is not None and price["currency"] == "GBP"
    assert D(partner["agency_markup_amount"]) == D("30.00"), "15 GBP per passenger"
    assert D(partner["net_amount"]) + D(partner["agency_markup_amount"]) == D(price["total_amount"])
    assert D(partner["commission_amount"]) > 0
    # B2C prices for the same route carry no partner block and no partner discount.
    public = await client.post("/v1/flights/search", headers={"X-Storefront-Host": "localhost"},
                               json={"origin": "LHR", "destination": "DXB",
                                     "departure_date": offer["journeys"][0]["segments"][0]["departure_at"][:10]})
    assert all(o["price"]["partner"] is None for o in public.json()["offers"])


async def test_partner_markups_api(client, as_user):
    owner, agent = as_user(SKY_OWNER), as_user(SKY_AGENT)
    rules = (await client.get("/v1/partner/markups", headers=owner)).json()
    assert any(r["name"] == "Skyline service charge" and r["in_force"] for r in rules)
    assert (await client.post("/v1/partner/markups", headers=agent,
                              json={"name": "Agent markup", "percent": "5"})).status_code == 403

    res = await client.post("/v1/partner/markups", headers=owner,
                            json={"name": "Peak season 5%", "percent": "5", "priority": 10})
    assert res.status_code == 201, res.json()
    rule = next(r for r in res.json() if r["name"] == "Peak season 5%")
    assert rule["kind"] == "agency_markup" and rule["currency"] == "GBP"
    try:
        p = saver((await search(client, agent))["offers"])["price"]["partner"]
        assert D(p["agency_markup_amount"]) == (D(p["net_amount"]) * D("0.05")).quantize(D("0.01"))
    finally:
        res = await client.post(f"/v1/partner/markups/{rule['id']}/end", headers=owner)
        assert res.status_code == 200
    p = saver((await search(client, agent))["offers"])["price"]["partner"]
    assert D(p["agency_markup_amount"]) == D("15.00")
    staff = (await client.get(f"/v1/admin/partners/{SKYLINE}/markups", headers=as_user(B2B))).json()
    assert {r["name"] for r in staff} >= {"Skyline service charge", "Peak season 5%"}


async def test_pricing_profile_crud_and_assignment(client, as_user):
    staff = as_user(B2B)
    assert (await client.post("/v1/admin/pricing-profiles", headers=as_user(SKY_OWNER),
                              json={"name": "Nope"})).status_code == 403
    name = f"Gold {uuid.uuid4().hex[:6]}"
    res = await client.post("/v1/admin/pricing-profiles", headers=staff, json={"name": name})
    assert res.status_code == 201, res.json()
    profile = res.json()
    assert (await client.post("/v1/admin/pricing-profiles", headers=staff,
                              json={"name": name})).json()["code"] == "duplicate_name"
    res = await client.post(f"/v1/admin/pricing-profiles/{profile['id']}/rules", headers=staff,
                            json={"kind": "markup", "name": "Gold markup", "percent": "0.5"})
    assert res.status_code == 201, res.json()
    res = await client.post(f"/v1/admin/pricing-profiles/{profile['id']}/rules", headers=staff,
                            json={"kind": "commission", "name": "Gold commission", "percent": "3"})
    profile = res.json()
    assert profile["rule_count"] == 2 and {r["kind"] for r in profile["rules"]} == {"markup", "commission"}

    agent = as_user(SKY_AGENT)
    before = saver((await search(client, agent))["offers"])["price"]["partner"]
    res = await client.put(f"/v1/admin/partners/{SKYLINE}/pricing-profile", headers=staff,
                           json={"pricing_profile_id": profile["id"]})
    assert res.status_code == 200, res.json()
    try:
        after = saver((await search(client, agent))["offers"])["price"]["partner"]
        assert D(after["commission_amount"]) > D(before["commission_amount"]), "3 % beats 1.5 %"
        assert D(after["net_amount"]) != D(before["net_amount"])
        res = await client.patch(f"/v1/admin/pricing-profiles/{profile['id']}", headers=staff,
                                 json={"status": "archived"})
        assert res.status_code == 409 and res.json()["code"] == "profile_in_use"
    finally:
        await client.put(f"/v1/admin/partners/{SKYLINE}/pricing-profile", headers=staff,
                         json={"pricing_profile_id": SEED_PROFILE})
    detail = (await client.get(f"/v1/admin/pricing-profiles/{profile['id']}", headers=staff)).json()
    rule = detail["rules"][0]
    detail = (await client.post(f"/v1/admin/pricing-profiles/{profile['id']}/rules/{rule['id']}/end",
                                headers=staff)).json()
    assert not next(r for r in detail["rules"] if r["id"] == rule["id"])["in_force"]
    res = await client.patch(f"/v1/admin/pricing-profiles/{profile['id']}", headers=staff,
                             json={"status": "archived"})
    assert res.status_code == 200 and res.json()["status"] == "archived"
    names = {p["name"] for p in (await client.get("/v1/admin/pricing-profiles", headers=staff)).json()}
    assert {"Agency Standard", name} <= names


# ------------------------------------------------------------------ wallet --
async def test_top_up_permissions_and_decline(client, as_user):
    owner = as_user(SKY_OWNER)
    assert (await top_up(client, as_user(SKY_AGENT), 100)).status_code == 403
    res = await top_up(client, owner, 50, token="tok_decline")
    assert res.status_code == 422 and res.json()["code"] == "payment_declined"

    before = D((await funds(client, owner))["wallet"]["balance"])
    res = await top_up(client, as_user(SKY_FINANCE), "1500.00")
    assert res.status_code == 201, res.json()
    assert D(res.json()["summary"]["wallet"]["balance"]) == before + D("1500.00")
    latest = (await client.get("/v1/partner/funds/transactions", headers=owner)).json()[0]
    assert latest["kind"] == "top_up" and D(latest["amount"]) == D("1500.00")
    # Agents see neither the wallet nor its history.
    assert (await client.get("/v1/partner/funds", headers=as_user(SKY_AGENT))).status_code == 403


async def test_wallet_booking_holds_captures_and_earns_commission(client, as_user):
    agent, owner = as_user(SKY_AGENT), as_user(SKY_OWNER)
    await top_up(client, owner, "2000.00")
    booking = await new_booking(client, agent)
    pp = booking["partner_pricing"]
    net, commission = D(pp["net_amount"]), D(pp["commission_amount"])
    assert net + D(pp["agency_markup_amount"]) == D(booking["total_amount"])
    options = {o["method"]: D(o["amount"]) for o in booking["payment_options"]}
    assert options == {"wallet": net, "credit": net, "card": D(booking["total_amount"])}

    before = await funds(client, owner)
    res = await pay(client, agent, booking["id"], "wallet")
    assert res.status_code == 200, res.json()
    booking = await get_booking(client, agent, booking["id"])
    assert booking["status"] == "ticketed", booking["history"]
    assert booking["partner_pricing"]["commission_status"] == "earned"
    after = await funds(client, owner)
    assert D(after["wallet"]["balance"]) == D(before["wallet"]["balance"]) - net
    assert D(after["wallet"]["held"]) == D(before["wallet"]["held"])
    assert D(after["earnings_payable"]) == D(before["earnings_payable"]) + commission
    kinds = [t["kind"] for t in (await client.get("/v1/partner/funds/transactions?account=wallet",
                                                  headers=owner)).json()[:2]]
    assert kinds == ["capture", "hold"]
    statement = (await client.get("/v1/partner/earnings", headers=owner)).json()
    assert any(i["booking_id"] == booking["id"] and i["kind"] == "commission" for i in statement["items"])

    # Cancelling refunds the wallet and takes back the commission in proportion to the refund (a Saver fare
    # only refunds taxes, so most of the commission stays earned).
    booking = await cancel(client, as_user, booking["id"])
    assert booking["status"] == "cancelled"
    refunded = D(booking["customer_refund_amount"])
    assert D(0) < refunded < net
    reversal = (commission * refunded / net).quantize(D("0.01"))
    final = await funds(client, owner)
    assert D(final["wallet"]["balance"]) == D(after["wallet"]["balance"]) + refunded
    assert D(final["earnings_payable"]) == D(before["earnings_payable"]) + commission - reversal
    item = next(i for i in (await client.get("/v1/partner/earnings", headers=owner)).json()["items"]
                if i["booking_id"] == booking["id"] and i["kind"] == "commission")
    assert item["status"] == "reversed" and D(item["reversed_amount"]) == reversal
    assert (await reconcile(client, as_user))["status"] == "ok"

    # A payout pays the kept part and settles the reversal; nothing is left owed for this booking.
    res = await pay_out(client, as_user)
    assert res.status_code == 201, res.json()
    assert D((await funds(client, owner))["earnings_payable"]) == 0
    assert (await reconcile(client, as_user))["status"] == "ok"


async def test_insufficient_wallet_funds(client, as_user):
    agent = as_user(SKY_AGENT)
    booking = await new_booking(client, agent)
    net = D(booking["partner_pricing"]["net_amount"])
    async with wallet_available(client, as_user, net - D("0.01")):
        res = await pay(client, agent, booking["id"], "wallet")
        assert res.status_code == 409 and res.json()["code"] == "insufficient_funds"
    assert (await get_booking(client, agent, booking["id"]))["status"] == "pending_payment"


async def test_card_payment_on_partner_booking_owes_agency_markup(client, as_user):
    agent = as_user(SKY_AGENT)
    booking = await new_booking(client, agent)
    assert (await pay(client, agent, booking["id"], "card")).status_code == 200
    statement = (await client.get("/v1/partner/earnings", headers=as_user(SKY_OWNER))).json()
    mine = {i["kind"]: D(i["amount"]) for i in statement["items"] if i["booking_id"] == booking["id"]}
    assert mine["agency_markup"] == D(booking["partner_pricing"]["agency_markup_amount"])
    assert mine["commission"] == D(booking["partner_pricing"]["commission_amount"])


# ------------------------------------------------------------------ credit --
async def test_credit_booking_limit_freeze_refund_and_settlement(client, as_user):
    agent, owner = as_user(SKY_AGENT), as_user(SKY_OWNER)
    await set_credit(client, as_user)
    booking = await new_booking(client, agent)
    net = D(booking["partner_pricing"]["net_amount"])
    before = (await funds(client, owner))["credit"]

    # Limit enforced before confirmation.
    await set_credit(client, as_user, limit=D(before["used"]) + D(before["held"]) + net - D("0.01"))
    try:
        res = await pay(client, agent, booking["id"], "credit")
        assert res.status_code == 409 and res.json()["code"] == "credit_limit_exceeded"
    finally:
        await set_credit(client, as_user)
    await set_credit(client, as_user, status="frozen")
    try:
        res = await pay(client, agent, booking["id"], "credit")
        assert res.status_code == 409 and res.json()["code"] == "credit_frozen"
    finally:
        await set_credit(client, as_user)

    assert (await pay(client, agent, booking["id"], "credit")).status_code == 200
    assert (await get_booking(client, agent, booking["id"]))["status"] == "ticketed"
    used = (await funds(client, owner))["credit"]
    assert D(used["used"]) == D(before["used"]) + net and D(used["held"]) == D(before["held"])

    # Settlement: partner pays part of what it owes; overpaying is refused.
    staff = as_user(FINANCE)
    res = await client.post(f"/v1/admin/partners/{SKYLINE}/credit/settlements",
                            headers=staff | {"Idempotency-Key": key()},
                            json={"amount": str(D(used["used"]) + 1), "reference": "BACS-TOO-MUCH"})
    assert res.status_code == 422 and res.json()["code"] == "overpayment"
    res = await client.post(f"/v1/admin/partners/{SKYLINE}/credit/settlements",
                            headers=as_user(SKY_OWNER) | {"Idempotency-Key": key()},
                            json={"amount": "10.00", "reference": "BACS-0001"})
    assert res.status_code == 403
    res = await client.post(f"/v1/admin/partners/{SKYLINE}/credit/settlements",
                            headers=staff | {"Idempotency-Key": key()},
                            json={"amount": "10.00", "reference": "BACS-0001"})
    assert res.status_code == 201, res.json()
    assert D(res.json()["summary"]["credit"]["used"]) == D(used["used"]) - D("10.00")

    # Cancelling reduces credit used by the refund.
    booking = await cancel(client, as_user, booking["id"])
    assert booking["status"] == "cancelled"
    assert D((await funds(client, owner))["credit"]["used"]) < D(used["used"]) - D("10.00")
    assert (await reconcile(client, as_user))["status"] == "ok"


# ---------------------------------------------------------------- earnings --
async def test_payout_and_clawback(client, as_user):
    agent, owner = as_user(SKY_AGENT), as_user(SKY_OWNER)
    await top_up(client, owner, "3000.00")
    res = await client.post(f"/v1/admin/partners/{SKYLINE}/earnings/payouts",
                            headers=owner | {"Idempotency-Key": key()})
    assert res.status_code == 403
    if await payable(client, as_user) > 0:       # start from nothing owed
        assert (await pay_out(client, as_user)).status_code == 201

    first = await new_booking(client, agent)
    assert (await pay(client, agent, first["id"], "wallet")).status_code == 200
    c1 = D(first["partner_pricing"]["commission_amount"])
    assert await payable(client, as_user) == c1
    wallet = D((await funds(client, owner))["wallet"]["balance"])
    res = await pay_out(client, as_user)
    assert res.status_code == 201 and D(res.json()["amount"]) == c1
    assert D(res.json()["summary"]["wallet"]["balance"]) == wallet + c1
    res = await pay_out(client, as_user)
    assert res.status_code == 409 and res.json()["code"] == "nothing_to_pay"

    # Cancelling after the payout: the refunded share of the commission is clawed back from the next one.
    cancelled = await cancel(client, as_user, first["id"])
    share = D(cancelled["customer_refund_amount"]) / D(first["partner_pricing"]["net_amount"])
    back = (c1 * share).quantize(D("0.01"))
    assert D(0) < back < c1
    assert await payable(client, as_user) == -back
    second = await new_booking(client, agent, adults=2)
    assert (await pay(client, agent, second["id"], "wallet")).status_code == 200
    c2 = D(second["partner_pricing"]["commission_amount"])
    assert await payable(client, as_user) == c2 - back
    res = await pay_out(client, as_user)
    assert res.status_code == 201 and D(res.json()["amount"]) == c2 - back
    assert await payable(client, as_user) == 0
    assert (await reconcile(client, as_user))["status"] == "ok"


# ------------------------------------------------------- finance controls --
async def test_adjustments_are_finance_only_and_audited(client, as_user):
    for who in (SKY_OWNER, B2B):
        res = await client.post(f"/v1/admin/partners/{SKYLINE}/wallet/adjustments",
                                headers=as_user(who) | {"Idempotency-Key": key()},
                                json={"amount": "5", "reason": "goodwill credit"})
        assert res.status_code == 403, who
    res = await client.put(f"/v1/admin/partners/{SKYLINE}/credit", headers=as_user(B2B),
                           json={"credit_limit": "99999"})
    assert res.status_code == 403
    before = D((await staff_funds(client, as_user))["wallet"]["balance"])
    out = await adjust(client, as_user, "25.00", "goodwill credit for delay")
    assert D(out["summary"]["wallet"]["balance"]) == before + D("25.00")
    avail = D(out["summary"]["wallet"]["available"])
    res = await client.post(f"/v1/admin/partners/{SKYLINE}/wallet/adjustments",
                            headers=as_user(FINANCE) | {"Idempotency-Key": key()},
                            json={"amount": str(-(avail + 1)), "reason": "too large a debit"})
    assert res.status_code == 409 and res.json()["code"] == "insufficient_funds"
    await adjust(client, as_user, "-25.00", "reverse goodwill credit")
    async with runtime().db.engine.connect() as conn:
        actions = (await conn.execute(text(
            "select count(*) from public.audit_logs where action = 'wallet.adjusted' and resource_id = :p"),
            {"p": SKYLINE})).scalar_one()
    assert actions >= 2


async def test_reconciliation_detects_a_tampered_projection(client, as_user):
    assert (await client.post("/v1/admin/reconciliation/runs", headers=as_user(B2B))).status_code == 403
    assert (await reconcile(client, as_user))["status"] == "ok"
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("update public.b2b_wallets set balance = balance + 1 where partner_id = :p"),
                           {"p": SKYLINE})
    try:
        run = await reconcile(client, as_user)
        assert run["status"] == "mismatch" and run["mismatches"]
        assert any(m.get("partner_id") == SKYLINE for m in run["mismatches"])
        async with runtime().db.engine.connect() as conn:  # finance staff are emailed
            alerts = (await conn.execute(text(
                "select recipient, payload from public.notifications_outbox where dedupe_key like :k"),
                {"k": f"recon-alert:{run['id']}:%"})).all()
        assert FINANCE in {a.recipient for a in alerts} and SKYLINE in alerts[0].payload["details"]
    finally:
        async with runtime().db.engine.begin() as conn:
            await conn.execute(text("update public.b2b_wallets set balance = balance - 1 where partner_id = :p"),
                               {"p": SKYLINE})
    runs = (await client.get("/v1/admin/reconciliation/runs", headers=as_user(FINANCE))).json()
    assert runs[0]["status"] == "mismatch" and runs[0]["triggered_by_name"]
    assert (await reconcile(client, as_user))["status"] == "ok"


# --------------------------------------------------------------- bank transfers --
async def test_wallet_top_up_by_bank_transfer(client, as_user):
    owner, agent, finance = as_user(SKY_OWNER), as_user(SKY_AGENT), as_user(FINANCE)
    before = D((await funds(client, owner))["wallet"]["balance"])
    ref = f"BT-{uuid.uuid4().hex[:8]}"
    res = await client.post("/v1/partner/wallet/bank-transfers", headers=owner,
                            json={"amount": "500.00", "reference": ref, "note": "March top-up"})
    assert res.status_code == 201, res.json()
    t = res.json()
    assert t["status"] == "pending" and t["currency"] == "GBP"
    assert (await client.post("/v1/partner/wallet/bank-transfers", headers=agent,
                              json={"amount": "5", "reference": "nope"})).status_code == 403

    # Finance sees it waiting and credits what actually arrived (bank charges took 2.50).
    pending = (await client.get("/v1/admin/finance/bank-transfers", headers=finance)).json()
    assert any(x["id"] == t["id"] for x in pending)
    assert (await client.get("/v1/admin/finance/bank-transfers", headers=owner)).status_code == 403
    res = await client.post(f"/v1/admin/finance/bank-transfers/{t['id']}/confirm", headers=finance,
                            json={"amount_received": "497.50", "note": "Bank fee deducted"})
    assert res.status_code == 200, res.json()
    assert res.json()["status"] == "credited" and D(res.json()["amount_received"]) == D("497.50")
    assert D((await funds(client, owner))["wallet"]["balance"]) == before + D("497.50")
    assert (await client.post(f"/v1/admin/finance/bank-transfers/{t['id']}/confirm", headers=finance,
                              json={"amount_received": "497.50"})).status_code == 409
    mine = (await client.get("/v1/partner/wallet/bank-transfers", headers=owner)).json()
    assert next(x for x in mine if x["id"] == t["id"])["status"] == "credited"
    txns = (await client.get("/v1/partner/funds/transactions?account=wallet", headers=owner)).json()
    assert any(x["kind"] == "top_up" and x["reference"] == ref for x in txns)

    # A transfer that never arrived is rejected; nothing moves.
    t2 = (await client.post("/v1/partner/wallet/bank-transfers", headers=owner,
                            json={"amount": "50", "reference": ref + "-2"})).json()
    res = await client.post(f"/v1/admin/finance/bank-transfers/{t2['id']}/reject", headers=finance,
                            json={"reason": "No matching payment on the statement"})
    assert res.json()["status"] == "rejected"
    assert D((await funds(client, owner))["wallet"]["balance"]) == before + D("497.50")
    run = await reconcile(client, as_user)
    assert run["status"] == "ok", run

    # Leave the wallet as we found it.
    res = await client.post(f"/v1/admin/partners/{SKYLINE}/wallet/adjustments",
                            headers=finance | {"Idempotency-Key": key()},
                            json={"amount": "-497.50", "reason": "Test clean-up of bank transfer"})
    assert res.status_code == 201, res.json()
