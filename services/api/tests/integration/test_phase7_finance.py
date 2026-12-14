"""Phase 7: finance & reporting — invoices, FIFO settlement matching, statements and ageing, chargebacks,
sales / supplier / partner reports and CSV export (blueprint P6).

Skyline trades on a 5,000 GBP credit line (seed). Other tests leave credit activity behind, so assertions
use differences and the invariant `credit used = outstanding - unapplied + unbilled`.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from tests.integration.test_phase3_agency import SKY_AGENT, SKY_BRANCH_MGR, SKY_OWNER, SKYLINE, key
from tests.integration.test_phase3_agency import pay as pay_by_card
from tests.integration.test_phase4_commercials import (
    FINANCE,
    funds,
    get_booking,
    new_booking,
    pay,
    reconcile,
    roomy_limit,
    set_credit,
)
from tests.integration.test_phase6_resellers import MERIDIAN_AGENT

pytestmark = pytest.mark.integration

D = Decimal
SKY_FINANCE = "finance@skyline.local"
CUSTOMER = "customer@flyzenia.local"
TODAY = datetime.now(UTC).date().isoformat()


async def ageing(client, as_user) -> dict:
    res = await client.get("/v1/admin/finance/ageing", headers=as_user(FINANCE))
    assert res.status_code == 200, res.json()
    return next(r for r in res.json() if r["partner_id"] == SKYLINE)


def assert_invariant(row: dict, used: Decimal) -> None:
    assert D(row["credit_used"]) == D(row["outstanding"]) - D(row["unapplied"]) + D(row["unbilled"])
    assert D(row["credit_used"]) == used
    buckets = ("current", "days_1_30", "days_31_60", "days_61_90", "days_over_90")
    assert sum(D(row[b]) for b in buckets) == D(row["outstanding"])


async def run_billing(client, as_user) -> list[dict]:
    res = await client.post("/v1/admin/finance/invoices/run", headers=as_user(FINANCE),
                            json={"period_to": TODAY, "partner_id": SKYLINE})
    assert res.status_code == 201, res.json()
    return res.json()["invoices"]


async def credit_booking(client, as_user) -> dict:
    agent = as_user(SKY_AGENT)
    booking = await new_booking(client, agent, name="Invoice Test Ltd")
    paid = await pay(client, agent, booking["id"], "credit")
    assert paid.status_code == 200, paid.json()
    booking = await get_booking(client, agent, booking["id"])
    assert booking["status"] == "ticketed", booking["history"]
    return booking


# ------------------------------------------------------------------ invoices --
async def test_billing_run_invoices_credit_activity_once(client, as_user):
    await set_credit(client, as_user)
    booking = await credit_booking(client, as_user)
    net = D(booking["partner_pricing"]["net_amount"])
    used = D((await funds(client, as_user(SKY_OWNER)))["credit"]["used"])
    before = await ageing(client, as_user)
    assert_invariant(before, used)
    assert D(before["unbilled"]) >= net

    # Only finance staff can bill; a future period is refused.
    res = await client.post("/v1/admin/finance/invoices/run", headers=as_user(SKY_OWNER), json={"period_to": TODAY})
    assert res.status_code == 403
    res = await client.post("/v1/admin/finance/invoices/run", headers=as_user(FINANCE),
                            json={"period_to": "2099-01-01", "partner_id": SKYLINE})
    assert res.status_code == 422 and res.json()["code"] == "future_period"

    issued = await run_billing(client, as_user)
    assert len(issued) == 1
    invoice = issued[0]
    assert invoice["invoice_number"].startswith("INV-") and D(invoice["total"]) == D(before["unbilled"])
    assert D(invoice["total"]) == D(invoice["charges"]) - D(invoice["credits"])
    assert await run_billing(client, as_user) == []          # every movement is billed once

    after = await ageing(client, as_user)
    assert D(after["unbilled"]) == 0
    assert_invariant(after, used)

    # Detail: the booking's line describes the trip.
    res = await client.get(f"/v1/admin/finance/invoices/{invoice['id']}", headers=as_user(FINANCE))
    assert res.status_code == 200, res.json()
    detail = res.json()
    assert len(detail["lines"]) == detail["line_count"]
    assert sum(D(line["amount"]) for line in detail["lines"]) == D(detail["total"])
    line = next(line for line in detail["lines"] if line["booking_reference"] == booking["reference"])
    assert line["kind"] == "charge" and D(line["amount"]) == net and booking["reference"] in line["description"]
    assert detail["bill_to"] and detail["payment_terms_days"] == 30

    # Invoices are immutable in the database.
    async with runtime().db.engine.begin() as conn:
        with pytest.raises(Exception, match=r"not allowed"):
            await conn.execute(text("update public.invoices set total = 0 where id = :id"), {"id": invoice["id"]})

    # Partner view: the company's finance user and owner see it; an agent and other partners do not.
    for user in (SKY_OWNER, SKY_FINANCE):
        res = await client.get("/v1/partner/invoices", headers=as_user(user))
        assert res.status_code == 200, res.json()
        assert invoice["id"] in [i["id"] for i in res.json()]
        res = await client.get(f"/v1/partner/invoices/{invoice['id']}", headers=as_user(user))
        assert res.status_code == 200 and len(res.json()["lines"]) == detail["line_count"]
    assert (await client.get("/v1/partner/invoices", headers=as_user(SKY_AGENT))).status_code == 403
    res = await client.get(f"/v1/partner/invoices/{invoice['id']}", headers=as_user(MERIDIAN_AGENT))
    assert res.status_code in (403, 404)
    assert (await client.get("/v1/admin/finance/invoices", headers=as_user(SKY_OWNER))).status_code == 403


async def test_settlement_applies_oldest_first_and_statement_balances(client, as_user):
    await set_credit(client, as_user)
    await credit_booking(client, as_user)
    await run_billing(client, as_user)
    invoices = (await client.get("/v1/partner/invoices", headers=as_user(SKY_OWNER))).json()
    unpaid = sorted((i for i in invoices if D(i["outstanding"]) > 0), key=lambda i: (i["issue_date"],
                                                                                     i["invoice_number"]))
    assert unpaid, invoices
    oldest = unpaid[0]

    res = await client.post(f"/v1/admin/partners/{SKYLINE}/credit/settlements",
                            headers=as_user(FINANCE) | {"Idempotency-Key": key()},
                            json={"amount": oldest["outstanding"], "reference": "BACS-INV-1"})
    assert res.status_code == 201, res.json()
    invoices = {i["id"]: i for i in (await client.get("/v1/partner/invoices", headers=as_user(SKY_OWNER))).json()}
    assert invoices[oldest["id"]]["status"] == "paid" and D(invoices[oldest["id"]]["outstanding"]) == 0
    for later in unpaid[1:]:
        assert invoices[later["id"]]["outstanding"] == later["outstanding"]

    used = D((await funds(client, as_user(SKY_OWNER)))["credit"]["used"])
    assert_invariant(await ageing(client, as_user), used)

    res = await client.get("/v1/partner/statement", headers=as_user(SKY_FINANCE))
    assert res.status_code == 200, res.json()
    s = res.json()
    balance = D(s["opening_balance"])
    for e in s["entries"]:
        balance += D(e["debit"]) - D(e["credit"])
        assert D(e["balance"]) == balance
    assert D(s["closing_balance"]) == balance
    assert any(e["kind"] == "payment" and e["reference"] == "BACS-INV-1" for e in s["entries"])
    # Closing balance is what is invoiced and unpaid, less payments not yet matched.
    assert balance == D(s["ageing"]["outstanding"]) - D(s["ageing"]["unapplied"])
    staff = await client.get(f"/v1/admin/finance/partners/{SKYLINE}/statement", headers=as_user(FINANCE))
    assert staff.json()["closing_balance"] == s["closing_balance"]
    assert (await client.get("/v1/partner/statement", headers=as_user(SKY_AGENT))).status_code == 403

    res = await client.get("/v1/admin/finance/invoices", headers=as_user(FINANCE),
                           params={"partner_id": SKYLINE, "status": "paid"})
    assert oldest["id"] in [i["id"] for i in res.json()]
    assert all(i["status"] == "paid" for i in res.json())


# --------------------------------------------------------------- chargebacks --
async def test_chargeback_lost_is_posted_and_books_still_balance(client, as_user):
    agent = as_user(SKY_AGENT)
    booking = await new_booking(client, agent, name="Chargeback Ltd")
    res = await pay_by_card(client, agent, booking["id"])
    assert res.status_code == 200, res.json()
    booking = await get_booking(client, agent, booking["id"])
    total = D(booking["total_amount"]) if "total_amount" in booking else D(booking["pricing"]["total_amount"])
    staff = as_user(FINANCE)
    body = {"booking_reference": booking["reference"], "amount": str(total + 1), "reason_code": "10.4"}

    assert (await client.post("/v1/admin/finance/disputes", headers=as_user(SKY_OWNER), json=body)).status_code == 403
    res = await client.post("/v1/admin/finance/disputes", headers=staff, json=body)
    assert res.status_code == 422 and res.json()["code"] == "amount_too_high"
    res = await client.post("/v1/admin/finance/disputes", headers=staff,
                            json=body | {"amount": "25.00", "provider_reference": "dp_test_1"})
    assert res.status_code == 201, res.json()
    dispute = res.json()
    assert dispute["status"] == "open" and dispute["booking_reference"] == booking["reference"]
    res = await client.post("/v1/admin/finance/disputes", headers=staff, json=body | {"amount": "1.00"})
    assert res.status_code == 409 and res.json()["code"] == "dispute_open"

    res = await client.post(f"/v1/admin/finance/disputes/{dispute['id']}/resolve", headers=staff,
                            json={"outcome": "lost", "note": "Evidence rejected"})
    assert res.status_code == 200 and res.json()["status"] == "lost"
    res = await client.post(f"/v1/admin/finance/disputes/{dispute['id']}/resolve", headers=staff,
                            json={"outcome": "won"})
    assert res.status_code == 409 and res.json()["code"] == "dispute_closed"

    async with runtime().db.engine.connect() as conn:
        rows = (await conn.execute(text(
            """select a.code, e.amount from public.ledger_entries e
               join public.ledger_transactions t on t.id = e.transaction_id
               join public.ledger_accounts a on a.id = e.account_id
               where t.external_ref = :r"""), {"r": f"chargeback:{dispute['id']}"})).all()
    assert {r.code: r.amount for r in rows} == {"chargeback_losses": D("25.00"), "psp_clearing": D("-25.00")}
    assert (await reconcile(client, as_user))["status"] == "ok"

    res = await client.get("/v1/admin/finance/disputes", headers=staff, params={"status": "lost"})
    assert dispute["id"] in [d["id"] for d in res.json()]
    res = await client.get("/v1/admin/finance/refunds", headers=staff)
    assert res.status_code == 200 and isinstance(res.json(), list)


# ------------------------------------------------------------------- reports --
async def test_reports_and_csv_export(client, as_user):
    staff = as_user(FINANCE)
    res = await client.get("/v1/admin/finance/reports/sales", headers=staff, params={"group_by": "channel"})
    assert res.status_code == 200, res.json()
    b2b = [r for r in res.json() if r["key"] == "b2b"]
    assert b2b and b2b[0]["bookings"] > 0
    for r in res.json():
        assert D(r["platform_margin"]) == (D(r["markup"]) + D(r["fees"]) - D(r["discount"]) - D(r["promo_discount"])
                                           - D(r["commission"]))
    for group in ("partner", "provider", "day", "month"):
        res = await client.get("/v1/admin/finance/reports/sales", headers=staff, params={"group_by": group})
        assert res.status_code == 200, (group, res.json())
    res = await client.get("/v1/admin/finance/reports/suppliers", headers=staff)
    assert res.status_code == 200 and any(r["ticketed"] > 0 for r in res.json())
    res = await client.get("/v1/admin/finance/reports/sales", headers=staff,
                           params={"from": "2026-01-01", "to": "2028-01-01"})
    assert res.status_code == 422 and res.json()["code"] == "bad_range"
    assert (await client.get("/v1/admin/finance/reports/sales", headers=as_user(SKY_OWNER))).status_code == 403

    # CSV: same rows as a download.
    res = await client.get("/v1/admin/finance/reports/sales", headers=staff,
                           params={"group_by": "channel", "format": "csv"})
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/csv")
    assert 'filename="sales-by-channel.csv"' in res.headers["content-disposition"]
    assert res.text.splitlines()[0].startswith("key,label,currency,bookings")
    res = await client.get("/v1/admin/finance/ageing", headers=staff, params={"format": "csv"})
    assert res.status_code == 200 and "partner_code" in res.text.splitlines()[0]
    res = await client.get("/v1/partner/invoices", headers=as_user(SKY_OWNER), params={"format": "csv"})
    assert res.status_code == 200 and res.text.startswith("id,invoice_number")

    # Partner sales: the owner sees every agent; a branch manager only their branch; agents have no reports.
    owner = await client.get("/v1/partner/reports/sales", headers=as_user(SKY_OWNER), params={"group_by": "agent"})
    assert owner.status_code == 200, owner.json()
    branch = await client.get("/v1/partner/reports/sales", headers=as_user(SKY_BRANCH_MGR),
                              params={"group_by": "agent"})
    assert branch.status_code == 200, branch.json()
    assert sum(r["bookings"] for r in branch.json()) <= sum(r["bookings"] for r in owner.json())
    assert sum(r["bookings"] for r in owner.json()) > 0
    for group in ("branch", "customer", "day", "month"):
        res = await client.get("/v1/partner/reports/sales", headers=as_user(SKY_OWNER), params={"group_by": group})
        assert res.status_code == 200, (group, res.json())
    assert (await client.get("/v1/partner/reports/sales", headers=as_user(SKY_AGENT))).status_code == 403
    assert (await client.get("/v1/partner/reports/sales", headers=as_user(CUSTOMER))).status_code == 403


# --------------------------------------------------------- overdue credit --
async def test_overdue_invoice_pauses_credit_and_sends_reminders(client, as_user, monkeypatch):
    from datetime import date, timedelta

    from app.core.jobs import run_job
    from app.modules.finance import invoicing

    await set_credit(client, as_user)
    await credit_booking(client, as_user)
    [invoice] = [i for i in await run_billing(client, as_user) if D(i["total"]) > 0]
    # 14 days after the due date (invoices are append-only, so move the clock instead).
    monkeypatch.setattr(invoicing, "today", lambda: date.fromisoformat(invoice["due_date"]) + timedelta(days=14))
    agent = as_user(SKY_AGENT)
    try:
        credit = (await funds(client, as_user(SKY_OWNER)))["credit"]
        assert credit["paused_for_overdue"] and credit["oldest_overdue_days"] >= 14 and credit["overdue_grace_days"] == 7
        booking = await new_booking(client, agent, name="Overdue Ltd")
        res = await pay(client, agent, booking["id"], "credit")
        assert res.status_code == 409 and res.json()["code"] == "credit_overdue", res.json()
        assert (await pay(client, agent, booking["id"], "wallet")).status_code == 200  # other methods still work

        assert await run_job("finance.overdue_reminders", {}) >= 1
        async with runtime().db.engine.connect() as conn:
            payload = (await conn.execute(text(
                "select payload from public.notifications_outbox where dedupe_key = :k"),
                {"k": f"invoice-overdue:{invoice['id']}:14"})).scalar_one()
        assert payload["invoice_number"] == invoice["invoice_number"] and "paused" in payload["consequence"]

        # Finance can switch the pause off for this partner (null grace).
        res = await client.put(f"/v1/admin/partners/{SKYLINE}/credit", headers=as_user(FINANCE), json={
            "credit_limit": str(await roomy_limit(client, as_user)), "status": "active", "payment_terms_days": 30,
            "overdue_grace_days": None})
        assert res.status_code == 200 and not res.json()["credit"]["paused_for_overdue"]
        booking = await new_booking(client, agent, name="Overdue Ltd")
        assert (await pay(client, agent, booking["id"], "credit")).status_code == 200
    finally:
        await set_credit(client, as_user)


# ------------------------------------------------- credit notes, PDF, webhooks --
async def test_credit_note_void_and_pdf(client, as_user):
    staff, owner = as_user(FINANCE), as_user(SKY_OWNER)
    await credit_booking(client, as_user)
    invoice = next(i for i in await run_billing(client, as_user) if i["partner_id"] == SKYLINE)
    used_before = D((await funds(client, owner))["credit"]["used"])
    url = f"/v1/admin/finance/invoices/{invoice['id']}/credit-notes"

    assert (await client.post(url, headers=owner, json={"amount": "10", "reason": "Goodwill"})).status_code == 403
    res = await client.post(url, headers=staff, json={"amount": str(D(invoice["outstanding"]) + 1), "reason": "Too much"})
    assert res.status_code == 422 and res.json()["code"] == "overcredit"
    res = await client.post(url, headers=staff, json={"amount": "10.00", "reason": "Goodwill for a late ticket"})
    assert res.status_code == 201, res.json()
    inv = res.json()
    assert D(inv["credited"]) == 10 and D(inv["outstanding"]) == D(invoice["outstanding"]) - 10
    assert inv["status"] in ("open", "partially_paid") and inv["credit_notes"][0]["credit_note_number"].startswith("CN-")
    assert D((await funds(client, owner))["credit"]["used"]) == used_before - 10
    assert_invariant(await ageing(client, as_user), used_before - 10)

    res = await client.post(url, headers=staff, json={"reason": "Billed in error"})   # void the rest
    assert res.status_code == 201, res.json()
    inv = res.json()
    assert inv["status"] == "credited" and D(inv["outstanding"]) == 0 and inv["credit_notes"][1]["voids_invoice"]
    assert D(inv["credited"]) == D(invoice["outstanding"])
    res = await client.post(url, headers=staff, json={"reason": "Again please"})
    assert res.status_code == 409 and res.json()["code"] == "nothing_outstanding"
    used = used_before - D(invoice["outstanding"])
    assert_invariant(await ageing(client, as_user), used)
    assert (await reconcile(client, as_user))["status"] == "ok"

    mine = (await client.get(f"/v1/partner/invoices/{invoice['id']}", headers=owner)).json()
    assert mine["status"] == "credited" and len(mine["credit_notes"]) == 2
    statement = (await client.get("/v1/partner/statement", headers=owner, params={"from": TODAY, "to": TODAY})).json()
    assert {e["reference"] for e in statement["entries"] if e["kind"] == "credit_note"} >= \
        {n["credit_note_number"] for n in mine["credit_notes"]}
    async with runtime().db.engine.connect() as conn:
        n = (await conn.execute(text("select count(*) from public.notifications_outbox where template = "
                                     "'credit_note_issued' and payload ->> 'invoice_number' = :i"),
                                {"i": invoice["invoice_number"]})).scalar_one()
    assert n == 2

    for path, who in ((f"/v1/admin/finance/invoices/{invoice['id']}/pdf", staff),
                      (f"/v1/partner/invoices/{invoice['id']}/pdf", owner)):
        res = await client.get(path, headers=who)
        assert res.status_code == 200 and res.headers["content-type"] == "application/pdf"
        assert res.content.startswith(b"%PDF-1.4") and res.content.rstrip().endswith(b"%%EOF")
        assert invoice["invoice_number"].encode() in res.content
    assert (await client.get(f"/v1/partner/invoices/{invoice['id']}/pdf",
                             headers=as_user(MERIDIAN_AGENT))).status_code in (403, 404)


async def test_chargeback_webhook_and_recovery_from_partner(client, as_user, monkeypatch):
    import json
    import time

    from pydantic import SecretStr

    from app.core.config import get_settings
    from app.modules.apidist.webhooks import signature

    monkeypatch.setattr(get_settings(), "payment_webhook_secret", SecretStr("whsec_test"))
    staff, agent, owner = as_user(FINANCE), as_user(SKY_AGENT), as_user(SKY_OWNER)
    booking = await new_booking(client, agent, name="Webhook Chargeback Ltd")
    assert (await pay_by_card(client, agent, booking["id"])).status_code == 200
    async with runtime().db.engine.connect() as conn:
        pay_ref = (await conn.execute(text(
            "select gateway_reference from public.payments where booking_id = :b and method = 'card'"),
            {"b": booking["id"]})).scalar_one()
    dispute_ref = f"dp_{uuid.uuid4().hex[:10]}"

    async def send(event, sign=True):
        body = json.dumps(event).encode()
        headers = {"content-type": "application/json"}
        if sign:
            headers["x-flyzenia-signature"] = signature("whsec_test", int(time.time()), body)
        return await client.post("/v1/webhooks/payments/mock", content=body, headers=headers)

    created = {"id": f"evt_{uuid.uuid4().hex}", "type": "dispute.created",
               "data": {"dispute_id": dispute_ref, "payment_reference": pay_ref, "amount": "30.00",
                        "reason_code": "13.1"}}
    assert (await send(created, sign=False)).status_code == 401
    res = await send(created)
    assert res.status_code == 200 and res.json()["status"] == "processed", res.json()
    assert (await send(created)).json()["status"] == "duplicate"
    unknown = await send({"id": f"evt_{uuid.uuid4().hex}", "type": "dispute.created",
                          "data": {"payment_reference": "nope", "amount": "1"}})
    assert unknown.json() == {"status": "ignored", "detail": "unknown payment"}
    disputes = (await client.get("/v1/admin/finance/disputes", headers=staff, params={"status": "open"})).json()
    dispute = next(d for d in disputes if d["provider_reference"] == dispute_ref)
    assert dispute["source"] == "webhook" and D(dispute["amount"]) == 30 and dispute["opened_by_name"] is None

    res = await send({"id": f"evt_{uuid.uuid4().hex}", "type": "dispute.closed",
                      "data": {"dispute_id": dispute_ref, "outcome": "lost"}})
    assert res.json()["status"] == "processed"
    disputes = (await client.get("/v1/admin/finance/disputes", headers=staff, params={"status": "lost"})).json()
    dispute = next(d for d in disputes if d["id"] == dispute["id"])
    assert dispute["recoverable"] and dispute["recovered_at"] is None

    # Recover the loss from Skyline's wallet (topped up so the test does not depend on other tests' balances).
    res = await client.post(f"/v1/admin/partners/{SKYLINE}/wallet/adjustments", headers=staff | {"Idempotency-Key": key()},
                            json={"amount": "30.00", "reason": "Test float for chargeback recovery"})
    assert res.status_code in (200, 201), res.json()
    before = D((await funds(client, owner))["wallet"]["available"])
    assert (await client.post(f"/v1/admin/finance/disputes/{dispute['id']}/recover",
                              headers=owner)).status_code == 403
    res = await client.post(f"/v1/admin/finance/disputes/{dispute['id']}/recover", headers=staff)
    assert res.status_code == 200, res.json()
    assert res.json()["recovered_at"] and not res.json()["recoverable"]
    assert D((await funds(client, owner))["wallet"]["available"]) == before - 30
    res = await client.post(f"/v1/admin/finance/disputes/{dispute['id']}/recover", headers=staff)
    assert res.status_code == 409 and res.json()["code"] == "already_recovered"
    async with runtime().db.engine.connect() as conn:
        rows = (await conn.execute(text(
            """select a.code, e.amount from public.ledger_entries e
               join public.ledger_transactions t on t.id = e.transaction_id
               join public.ledger_accounts a on a.id = e.account_id where t.external_ref = :r"""),
            {"r": f"chargeback-recovery:{dispute['id']}"})).all()
    assert {r.code: r.amount for r in rows} == {"partner_wallet": D("30.00"), "chargeback_losses": D("-30.00")}
    assert (await reconcile(client, as_user))["status"] == "ok"


async def test_saved_and_scheduled_reports(client, as_user):
    from app.modules.finance.saved_reports import scheduled_reports

    staff, owner = as_user(FINANCE), as_user(SKY_OWNER)
    tag = uuid.uuid4().hex[:6]
    weekly_name, monthly_name = f"Weekly sales by channel {tag}", f"Agents this month {tag}"
    res = await client.post("/v1/reports/saved", headers=owner, json={"name": "Platform sales", "report": "sales"})
    assert res.status_code == 403, "a partner cannot save a staff report"
    res = await client.post("/v1/reports/saved", headers=staff, json={
        "name": weekly_name, "report": "sales", "group_by": "channel", "date_range": "last_7_days",
        "schedule": "weekly"})
    assert res.status_code == 201, res.json()
    weekly = res.json()
    res = await client.post("/v1/reports/saved", headers=owner, json={
        "name": monthly_name, "report": "partner_sales", "group_by": "agent", "date_range": "month_to_date",
        "schedule": "monthly"})
    assert res.status_code == 201, res.json()
    monthly = res.json()
    mine = [r["id"] for r in (await client.get("/v1/reports/saved", headers=owner)).json()]
    assert monthly["id"] in mine and weekly["id"] not in mine, "each user sees only their own"
    assert (await client.post(f"/v1/reports/saved/{weekly['id']}/send", headers=owner)).status_code == 404

    res = await client.post(f"/v1/reports/saved/{monthly['id']}/send", headers=owner)
    assert res.status_code == 200 and res.json()["last_sent_at"]

    async def mails(name):
        async with runtime().db.engine.connect() as conn:
            return (await conn.execute(text("select recipient, payload from public.notifications_outbox where "
                                            "template = 'scheduled_report' and payload ->> 'name' = :n"),
                                       {"n": name})).all()

    assert [m.recipient for m in await mails(monthly_name)] == [SKY_OWNER]
    # A Monday in the future: the weekly report goes; the monthly one is not due (not the 1st).
    await scheduled_reports("2030-01-07")
    sent = await mails(weekly_name)
    assert FINANCE in [m.recipient for m in sent] and "bookings" in sent[-1].payload["table"] + "No bookings"
    assert len(await mails(monthly_name)) == 1
    await scheduled_reports("2030-01-07")
    assert len(await mails(weekly_name)) == len(sent), "once a day"

    res = await client.patch(f"/v1/reports/saved/{weekly['id']}", headers=staff, json={"schedule": "none"})
    assert res.json()["schedule"] == "none"
    for r, who in ((weekly, staff), (monthly, owner)):
        assert (await client.delete(f"/v1/reports/saved/{r['id']}", headers=who)).status_code == 204
