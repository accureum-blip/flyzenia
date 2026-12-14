"""Cruises booked on a deposit (docs/AGENCY_CRM.md, part G): the card pays the deposit, the line confirms the
cabin, the balance is paid later and only then are vouchers issued. Cancelling before the balance forfeits the
deposit; reminders go out a week before the due date; staff can list balances due."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from app.modules.bookings.fulfilment import balance_reminders
from tests.integration.test_phase1_booking import ADMIN, balance, key, ledger_for, pay
from tests.integration.test_phase8_white_label import CUSTOMER
from tests.integration.test_products import book

pytestmark = pytest.mark.integration
FAR = datetime.now(UTC).date() + timedelta(days=120)



async def cruise_offer(client, h, port="BCN", start=FAR):
    res = await client.post("/v1/products/cruise/search", headers=h, json={
        "location": port, "start_date": start.isoformat(), "end_date": (start + timedelta(days=7)).isoformat(),
        "adults": 2})
    assert res.status_code == 200, res.json()
    return res.json()["offers"][0]


async def outbox(booking_id):
    async with runtime().db.engine.connect() as conn:
        return (await conn.execute(text(
            "select template, payload from public.notifications_outbox where dedupe_key like :k order by created_at"),
            {"k": f"%:{booking_id}"})).all()


async def pay_balance(client, h, booking_id, token="tok_visa"):
    return await client.post(f"/v1/bookings/{booking_id}/balance-payment", json={"payment_token": token},
                             headers=h | {"Idempotency-Key": key()})


async def test_deposit_then_balance_then_vouchers(client, as_user):
    h = as_user(CUSTOMER)
    offer = await cruise_offer(client, h)
    dep = offer["deposit"]
    total = D(offer["price"]["total_amount"])
    assert dep is not None and D(dep["amount"]) + D(dep["balance_amount"]) == total
    assert D(dep["amount"]) == (total * D("0.20")).quantize(D("0.01"))
    assert dep["balance_due_at"].startswith((FAR - timedelta(days=60)).isoformat())
    assert "non-refundable" in offer["cancellation_policy"]
    # Close to sailing the line wants everything at once.
    assert (await cruise_offer(client, h, start=datetime.now(UTC).date() + timedelta(days=40)))["deposit"] is None

    created = (await book(client, h, offer, product="cruise")).json()
    assert created["deposit"]["amount"] == dep["amount"] and created["deposit"]["balance_paid_at"] is None
    assert created["payment_options"] == [{"method": "card", "amount": dep["amount"]}]
    assert (await pay_balance(client, h, created["id"])).json()["code"] == "not_payable"   # deposit first

    assert (await pay(client, h, created["id"])).status_code == 200
    b = (await client.get(f"/v1/bookings/{created['id']}", headers=h)).json()
    assert b["status"] == "confirmed" and b["ticketed_at"] is None, b["history"]
    assert [(p["purpose"], p["status"], p["amount"]) for p in b["payments"]] == [
        ("deposit", "captured", dep["amount"])]
    assert b["can_pay_balance"] and not b["deposit"]["overdue"]
    assert [s.template for s in await outbox(b["id"])] == ["deposit_confirmed"]
    rows = await ledger_for(b["id"])
    assert balance(rows, "customer_deposits") == -D(dep["amount"])

    # Staff see it among balances due (not yet overdue).
    staff = as_user(ADMIN)
    due = (await client.get("/v1/admin/bookings?balance=due", headers=staff)).json()
    assert any(x["id"] == b["id"] and x["balance_due_at"] for x in due)
    overdue = (await client.get("/v1/admin/bookings?balance=overdue", headers=staff)).json()
    assert all(x["id"] != b["id"] for x in overdue)

    # A week before the due date the customer is reminded, once.
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("update public.bookings set balance_due_at = now() + interval '3 days' "
                                "where id = :b"), {"b": b["id"]})
    await balance_reminders()
    await balance_reminders()
    sent = await outbox(b["id"])
    assert [s.template for s in sent] == ["deposit_confirmed", "balance_due"]
    assert sent[1].payload["balance"] == dep["balance_amount"]

    declined = await pay_balance(client, h, b["id"], token="tok_decline")
    assert declined.status_code == 200 and declined.json()["can_pay_balance"]
    assert declined.json()["payments"][-1]["purpose"] == "balance" and declined.json()["payments"][-1]["status"] == "failed"
    res = await pay_balance(client, h, b["id"])
    assert res.status_code == 200, res.json()
    b = (await client.get(f"/v1/bookings/{b['id']}", headers=h)).json()
    assert b["status"] == "ticketed" and b["deposit"]["balance_paid_at"] and not b["can_pay_balance"], b["history"]
    assert all(p["ticket_number"] for p in b["passengers"])
    assert (await pay_balance(client, h, b["id"])).json()["code"] == "balance_paid"
    rows = await ledger_for(b["id"])
    assert balance(rows, "customer_deposits") == 0 and balance(rows, "psp_clearing") == total


async def test_cancelling_before_the_balance_forfeits_the_deposit(client, as_user):
    h = as_user(CUSTOMER)
    offer = await cruise_offer(client, h, port="PMI")
    created = (await book(client, h, offer, product="cruise")).json()
    await pay(client, h, created["id"])
    res = await client.post(f"/v1/bookings/{created['id']}/cancel", json={"reason": "plans changed"},
                            headers=h | {"Idempotency-Key": key()})
    assert res.status_code == 200, res.json()
    b = (await client.get(f"/v1/bookings/{created['id']}", headers=h)).json()
    assert b["status"] == "cancelled" and b["customer_refund_amount"] is None, b["history"]
    assert not b["can_pay_balance"]
    rows = await ledger_for(b["id"])
    deposit = D(offer["deposit"]["amount"])
    assert balance(rows, "customer_deposits") == 0 and balance(rows, "psp_clearing") == deposit
    # The line keeps its own deposit; the rest of ours (markup share) is retained revenue.
    kept = -balance(rows, "supplier_payable") - balance(rows, "cancellation_revenue")
    assert kept == deposit and balance(rows, "supplier_payable") < 0
