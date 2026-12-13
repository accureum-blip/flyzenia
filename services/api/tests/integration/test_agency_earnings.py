"""Agency earnings and payouts (docs/AGENCY_CRM.md, part B)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from app.modules.ledger.service import credit, debit, post
from app.modules.whitelabel.billing import PLATFORM_TENANT
from tests.integration.test_phase1_booking import ADMIN, SHOPPER, balance, book_and_pay, key, ledger_for
from tests.integration.test_phase8_white_label import B2B, BRAND_ADMIN, CUSTOMER, DEMO, FINANCE

pytestmark = pytest.mark.integration


async def statement(client, headers, tenant=DEMO, **params):
    res = await client.get(f"/v1/tenants/{tenant}/earnings", headers=headers, params=params)
    assert res.status_code == 200, res.json()
    return res.json()


def line(st, booking_id, kind="earning"):
    return next(x for x in st["lines"] if x["booking_id"] == booking_id and x["kind"] == kind)


async def test_agency_earns_its_markup_and_fee_and_refunds_take_a_share_back(client, as_user):
    booking = await book_and_pay(client, as_user(SHOPPER))
    assert booking["status"] == "ticketed" and booking["sales_channel"] == "white_label"
    snap = (await client.get(f"/v1/bookings/{booking['id']}", headers=as_user(ADMIN))).json()["commercial"]
    markup, fees = D(snap["markup_amount"]), D(snap["fees_amount"])
    assert markup > 0 and fees > 0

    # The agency's own markup and fee are owed to it, not platform revenue.
    st = await statement(client, as_user(BRAND_ADMIN))
    earned = line(st, booking["id"])
    assert (D(earned["markup_amount"]), D(earned["fees_amount"]), D(earned["amount"])) == (markup, fees, markup + fees)
    assert earned["booking_reference"] == booking["reference"] and earned["payout_id"] is None
    rows = await ledger_for(booking["id"])
    assert balance(rows, "agency_earnings_payable") == -(markup + fees)
    assert balance(rows, "markup_revenue") == 0 and balance(rows, "fee_revenue") == 0
    assert sum(r.amount for r in rows) == 0

    # Saver: taxes come back, so the same share of the earning is taken back.
    res = await client.post(f"/v1/bookings/{booking['id']}/cancel", json={"reason": "plans changed"},
                            headers=as_user(SHOPPER) | {"Idempotency-Key": key()})
    assert res.status_code == 200, res.json()
    final = (await client.get(f"/v1/bookings/{booking['id']}", headers=as_user(SHOPPER))).json()
    share = D(final["customer_refund_amount"]) / D(final["total_amount"])
    back = line(await statement(client, as_user(BRAND_ADMIN)), booking["id"], "reversal")
    assert D(back["refund_share"]).quantize(D("0.0001")) == share.quantize(D("0.0001"))
    assert D(back["amount"]) == -((markup * share).quantize(D("0.01")) + (fees * share).quantize(D("0.01")))
    rows = await ledger_for(booking["id"])
    assert balance(rows, "agency_earnings_payable") == -(markup + fees + D(back["amount"]))
    assert balance(rows, "markup_revenue") + balance(rows, "fee_revenue") == D(back["amount"])
    assert sum(r.amount for r in rows) == 0

    # Brand users read only their own statement; shoppers none.
    assert (await client.get(f"/v1/tenants/{DEMO}/earnings", headers=as_user(CUSTOMER))).status_code == 403
    res = await client.get(f"/v1/tenants/{DEMO}/earnings", headers=as_user(BRAND_ADMIN), params={"format": "csv"})
    assert res.status_code == 200 and booking["reference"] in res.text


async def test_payout_deducts_open_bills_and_settles_everything_owed(client, as_user):
    await book_and_pay(client, as_user(SHOPPER))
    finance = as_user(FINANCE)
    [before] = [b for b in (await client.get("/v1/admin/agency-earnings", headers=finance)).json()
                if b["tenant_id"] == DEMO and b["currency"] == "EUR"]
    owed = D(before["owed"])
    assert owed > 0

    old = date(1900, 1, 1) + timedelta(days=uuid.uuid4().int % 36000)   # a free (tenant, period) slot
    # An open bill the earnings cover, and one too big to fit: only the first is deducted.
    async with runtime().db.engine.begin() as conn:
        small, big = [(await conn.execute(text(
            """insert into public.tenant_bills (tenant_id, period_from, period_to, due_date, currency,
                                                subscription_fee, bookings, billable_bookings, booking_fees,
                                                sales_volume, sales_fees, total)
               values (:t, :f, :f, current_date, 'EUR', :a, 0, 0, 0, 0, 0, :a) returning id, bill_number"""),
            {"t": DEMO, "f": f, "a": a})).one() for f, a in ((old, D("1.00")), (old + timedelta(days=1), owed + 1))]
    async with runtime().db.unit_of_work(None) as uow:      # as the monthly bill run posts them
        for bill, amount in ((small, D("1.00")), (big, owed + 1)):
            await post(uow, tenant_id=PLATFORM_TENANT, kind="subscription_bill", external_ref=f"tenant_bill:{bill.id}",
                       description=f"Bill {bill.bill_number}", currency="EUR",
                       lines=[debit("tenant_receivable", amount, DEMO), credit("subscription_revenue", amount)])
    try:
        [b] = [b for b in (await client.get("/v1/admin/agency-earnings", headers=finance)).json()
               if b["tenant_id"] == DEMO and b["currency"] == "EUR"]
        assert D(b["open_bills"]) == owed + 2 and D(b["net_payable"]) == owed - 1

        url = f"/v1/admin/tenants/{DEMO}/payouts"
        body = {"currency": "eur", "reference": "BACS-PAY-1"}
        assert (await client.post(url, headers=as_user(B2B) | {"Idempotency-Key": key()}, json=body)).status_code \
            == 403
        assert (await client.post(url, headers=as_user(BRAND_ADMIN) | {"Idempotency-Key": key()},
                                  json=body)).status_code == 403
        k = key()
        res = await client.post(url, headers=finance | {"Idempotency-Key": k}, json=body)
        assert res.status_code == 201, res.json()
        p = res.json()
        assert p["payout_number"].startswith("PAY-") and p["currency"] == "EUR"
        assert (D(p["earnings_amount"]), D(p["bills_offset"]), D(p["amount"])) == (owed, D("1.00"), owed - 1)
        assert p["bill_numbers"] == [small.bill_number] and p["lines"] >= 1
        again = await client.post(url, headers=finance | {"Idempotency-Key": k}, json=body)
        assert again.json()["id"] == p["id"]
        res = await client.post(url, headers=finance | {"Idempotency-Key": key()}, json=body)
        assert res.status_code == 409 and res.json()["code"] == "nothing_to_pay"

        bills = {x["id"]: x for x in (await client.get(f"/v1/tenants/{DEMO}/bills", headers=as_user(BRAND_ADMIN))).json()}
        assert bills[str(small.id)]["status"] == "paid"
        assert bills[str(small.id)]["paid_reference"] == f"Deducted from payout {p['payout_number']}"
        assert bills[str(big.id)]["status"] != "paid"

        mine = (await client.get(f"/v1/tenants/{DEMO}/payouts", headers=as_user(BRAND_ADMIN))).json()
        assert mine[0]["id"] == p["id"] and mine[0]["reference"] == "BACS-PAY-1"
        st = await statement(client, as_user(BRAND_ADMIN))
        settled = [x for x in st["lines"] if x["payout_id"] == p["id"]]
        assert all(x["payout_number"] == p["payout_number"] for x in settled)
        assert sum(D(x["amount"]) for x in settled) == owed and len(settled) == p["lines"]
        eur = next(x for x in st["period"] if x["currency"] == "EUR")
        assert D(eur["paid_out"]) >= owed - 1
        assert not any(b["currency"] == "EUR" and D(b["owed"]) for b in st["balances"])

        res = await client.post("/v1/admin/reconciliation/runs", headers=finance)
        assert res.status_code == 201 and res.json()["status"] == "ok", res.json()
        with pytest.raises(Exception, match="only be linked to a payout"):
            async with runtime().db.engine.begin() as conn:
                await conn.execute(text("update public.tenant_earnings set amount = 0 where payout_id = :p"),
                                   {"p": p["id"]})
    finally:
        # Leave no open bill behind for the dunning tests.
        res = await client.post(f"/v1/admin/tenant-bills/{big.id}/paid", headers=finance, json={"reference": "test"})
        assert res.status_code in (200, 409)
