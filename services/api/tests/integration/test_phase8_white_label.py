"""Phase 8: white-label brands — onboarding and lifecycle, theme and settings, domains, brand pricing, brand users,
brand-scoped data, subscription bills (blueprint §4.5).

Seed: "Demo Travel Brand" (demo.localhost, EUR; also sells GBP and USD) on the Starter plan since two months ago,
administered by brandadmin@demo.local. Domain verification runs in mock mode: names under .test and .localhost
count as correctly configured, anything else as missing its TXT record.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.runtime import runtime
from tests.integration.test_phase3_agency import key

pytestmark = pytest.mark.integration

D = Decimal
DEMO = "00000000-0000-0000-0000-0000000000b1"
PLATFORM = "00000000-0000-0000-0000-000000000001"
BRAND_ADMIN = "brandadmin@demo.local"
B2B = "b2b@flyzenia.local"
FINANCE = "finance@flyzenia.local"
CUSTOMER = "customer@flyzenia.local"
STOREFRONT = {"X-Storefront-Host": "demo.localhost"}
DEPART = (datetime.now(UTC).date() + timedelta(days=45)).isoformat()
BRANDING = {"display_name": "Demo Travel Brand", "tagline": "Fly further for less", "primary_color": "#0f766e",
            "accent_color": "#f97316", "font": "rounded", "hero_heading": "Where to next?",
            "hero_text": "Compare fares from leading airlines and book in minutes.",
            "footer_text": "Demo Travel Brand GmbH · Musterstraße 1 · Berlin", "support_email": "help@demo.local",
            "support_phone": "+49 30 1234567"}
SETTINGS = {"default_currency": "EUR", "currencies": ["EUR", "GBP", "USD"], "products": ["flights"],
            "customer_signup": True}


async def search(client, headers, **extra):
    body = {"origin": "LHR", "destination": "DXB", "departure_date": DEPART, "adults": 1} | extra
    return await client.post("/v1/flights/search", json=body, headers=headers)


def saver_total(result: dict) -> Decimal:
    return D(next(o for o in result["offers"] if o["fare"]["brand"] == "Saver")["price"]["total_amount"])


@pytest.fixture
async def demo_restored(client, as_user):
    yield
    admin = as_user(BRAND_ADMIN)
    assert (await client.put(f"/v1/tenants/{DEMO}/branding", headers=admin, json=BRANDING)).status_code == 200
    assert (await client.put(f"/v1/tenants/{DEMO}/settings", headers=admin, json=SETTINGS)).status_code == 200
    res = await client.put(f"/v1/admin/tenants/{DEMO}/allowed-products", headers=as_user(B2B),
                           json={"allowed_products": ["flights"]})
    assert res.status_code == 200


async def new_brand(client, as_user, plan="starter", trial_days=0) -> dict:
    code = f"t{uuid.uuid4().hex[:8]}"
    res = await client.post("/v1/admin/tenants", headers=as_user(B2B) | {"Idempotency-Key": key()}, json={
        "code": code, "name": f"Sunny {code}", "legal_name": f"Sunny {code} Ltd", "contact_email": f"{code}@sunny.test",
        "default_currency": "GBP", "plan_code": plan, "trial_days": trial_days,
        "admin_email": f"admin-{code}@sunny.test", "admin_name": "Sam Sunny"})
    assert res.status_code == 201, res.json()
    return res.json()


# --------------------------------------------------------------- onboarding --
async def test_onboarding_lifecycle_and_access(client, as_user):
    brand = await new_brand(client, as_user, trial_days=14)
    tid, host = brand["id"], f"{brand['code']}.localhost"
    assert brand["status"] == "pending" and brand["kind"] == "white_label"
    assert [(d["domain"], d["kind"], d["status"], d["is_primary"]) for d in brand["domains"]] == \
        [(host, "platform", "verified", True)]
    assert brand["subscription"]["plan_code"] == "starter" and brand["subscription"]["in_trial"]
    assert brand["settings"] == {"default_currency": "GBP", "currencies": ["GBP"], "products": ["flights"],
                                 "customer_signup": True, "allowed_products": ["flights"]}
    assert brand["go_live_blockers"] == [] and brand["storefront_url"].startswith(f"http://{host}")

    # The first administrator is invited.
    res = await client.get(f"/v1/tenants/{tid}/users", headers=as_user(B2B))
    assert [(u["email"], u["roles"], u["status"]) for u in res.json()] == \
        [(f"admin-{brand['code']}@sunny.test", ["tenant_admin"], "invited")]
    async with runtime().db.engine.connect() as conn:
        sent = (await conn.execute(text(
            "select count(*) from public.notifications_outbox where template = 'tenant_invitation' and recipient = :e"),
            {"e": f"admin-{brand['code']}@sunny.test"})).scalar_one()
    assert sent == 1

    # Not live until activated; suspension takes it offline again.
    assert (await client.get("/v1/tenants/resolve", params={"host": host})).status_code == 404
    res = await client.post(f"/v1/admin/tenants/{tid}/activate", headers=as_user(B2B))
    assert res.status_code == 200 and res.json()["status"] == "active"
    res = await client.get("/v1/tenants/resolve", params={"host": host})
    assert res.status_code == 200 and res.json()["branding"]["display_name"] == brand["name"]
    assert (await client.get("/v1/edge/tls-allowed", params={"domain": host})).status_code == 200
    res = await search(client, {"X-Storefront-Host": host})
    assert res.status_code == 200 and res.json()["currency"] == "GBP"

    res = await client.post(f"/v1/admin/tenants/{tid}/suspend", headers=as_user(B2B), json={})
    assert res.status_code == 422 and res.json()["code"] == "reason_required"
    res = await client.post(f"/v1/admin/tenants/{tid}/suspend", headers=as_user(B2B), json={"reason": "Unpaid bills"})
    assert res.status_code == 200 and res.json()["status"] == "suspended"
    assert (await client.get("/v1/tenants/resolve", params={"host": host})).status_code == 404
    assert (await client.get("/v1/edge/tls-allowed", params={"domain": host})).status_code == 404
    assert (await search(client, {"X-Storefront-Host": host})).status_code == 404
    res = await client.post(f"/v1/admin/tenants/{PLATFORM}/suspend", headers=as_user(B2B), json={"reason": "x"})
    assert res.status_code == 409

    # Who may do what.
    assert (await client.get("/v1/admin/tenants", headers=as_user(FINANCE))).status_code == 200
    body = {"code": "nope1", "name": "Nope", "legal_name": "Nope Ltd", "contact_email": "a@nope.test",
            "default_currency": "GBP", "plan_code": "starter", "admin_email": "b@nope.test", "admin_name": "Nope"}
    res = await client.post("/v1/admin/tenants", headers=as_user(FINANCE) | {"Idempotency-Key": key()}, json=body)
    assert res.status_code == 403
    assert (await client.get("/v1/admin/tenants", headers=as_user(BRAND_ADMIN))).status_code == 403
    assert (await client.get(f"/v1/tenants/{tid}", headers=as_user(BRAND_ADMIN))).status_code == 403
    assert (await client.get(f"/v1/tenants/{DEMO}", headers=as_user(CUSTOMER))).status_code == 403
    assert (await client.get(f"/v1/tenants/{DEMO}", headers=as_user(BRAND_ADMIN))).status_code == 200


# ----------------------------------------------------------- theme/settings --
async def test_branding_and_settings_drive_the_storefront(client, as_user, demo_restored):
    admin = as_user(BRAND_ADMIN)
    res = await client.put(f"/v1/tenants/{DEMO}/branding", headers=admin,
                           json=BRANDING | {"primary_color": "#123ABC", "tagline": "New tagline"})
    assert res.status_code == 200 and res.json()["primary_color"] == "#123abc"
    public = (await client.get("/v1/tenants/resolve", params={"host": "demo.localhost"})).json()
    assert public["branding"]["tagline"] == "New tagline" and public["currencies"] == ["EUR", "GBP", "USD"]
    res = await client.put(f"/v1/tenants/{DEMO}/branding", headers=admin, json=BRANDING | {"primary_color": "red"})
    assert res.status_code == 422
    res = await client.post(f"/v1/tenants/{DEMO}/branding/logo", headers=admin,
                            files={"file": ("logo.svg", b"<svg/>", "image/svg+xml")})
    assert res.status_code == 422 and res.json()["code"] == "unsupported_image"

    # Shoppers pick any of the brand's currencies; others fall back to the default.
    assert (await search(client, STOREFRONT | {"X-Currency": "GBP"})).json()["currency"] == "GBP"
    assert (await search(client, STOREFRONT | {"X-Currency": "JPY"})).json()["currency"] == "EUR"
    res = await client.put(f"/v1/tenants/{DEMO}/settings", headers=admin,
                           json=SETTINGS | {"currencies": ["EUR", "INR"]})
    assert res.status_code == 422 and res.json()["code"] == "fx_missing"

    # Turning flights off closes the flight search (once the platform allows the brand another product).
    res = await client.put(f"/v1/admin/tenants/{DEMO}/allowed-products", headers=as_user(B2B),
                           json={"allowed_products": ["flights", "hotels"]})
    assert res.status_code == 200
    res = await client.put(f"/v1/tenants/{DEMO}/settings", headers=admin, json=SETTINGS | {"products": ["hotels"]})
    assert res.status_code == 200
    res = await search(client, STOREFRONT)
    assert res.status_code == 403 and res.json()["code"] == "product_disabled"


# ------------------------------------------------------------------ domains --
async def test_custom_domains_verification_and_limits(client, as_user):
    brand = await new_brand(client, as_user)          # Starter: two custom domains
    tid, admin = brand["id"], as_user(B2B)
    good = f"book.{brand['code']}.test"
    res = await client.post(f"/v1/tenants/{tid}/domains", headers=admin, json={"domain": f"https://{good.upper()}/"})
    assert res.status_code == 201, res.json()
    d1 = res.json()
    assert d1["domain"] == good and d1["status"] == "pending"
    assert {r["type"] for r in d1["dns_records"]} == {"CNAME", "TXT"}
    assert next(r for r in d1["dns_records"] if r["type"] == "TXT")["name"] == f"_flyzenia-verify.{good}"
    res = await client.post(f"/v1/tenants/{tid}/domains/{d1['id']}/primary", headers=admin)
    assert res.status_code == 409 and res.json()["code"] == "domain_unverified"

    res = await client.post(f"/v1/tenants/{tid}/domains", headers=admin, json={"domain": f"{brand['code']}.example.com"})
    d2 = res.json()
    res = await client.post(f"/v1/tenants/{tid}/domains/{d2['id']}/verify", headers=admin)
    assert res.json()["status"] == "pending" and "not found" in res.json()["last_error"]
    res = await client.post(f"/v1/tenants/{tid}/domains", headers=admin, json={"domain": f"x.{brand['code']}.test"})
    assert res.status_code == 409 and res.json()["code"] == "domain_limit"
    res = await client.post(f"/v1/tenants/{tid}/domains", headers=admin, json={"domain": good})
    assert res.status_code == 409
    res = await client.post(f"/v1/tenants/{tid}/domains", headers=admin, json={"domain": "shop.localhost"})
    assert res.status_code == 422 and res.json()["code"] == "reserved_domain"

    res = await client.post(f"/v1/tenants/{tid}/domains/{d1['id']}/verify", headers=admin)
    assert res.json()["status"] == "verified"
    res = await client.post(f"/v1/tenants/{tid}/domains/{d1['id']}/primary", headers=admin)
    assert [d["domain"] for d in res.json() if d["is_primary"]] == [good]
    await client.post(f"/v1/admin/tenants/{tid}/activate", headers=admin)
    assert (await client.get("/v1/tenants/resolve", params={"host": good})).json()["id"] == tid
    assert (await client.get("/v1/edge/tls-allowed", params={"domain": good})).status_code == 200
    assert (await client.get("/v1/edge/tls-allowed", params={"domain": d2["domain"]})).status_code == 404

    res = await client.delete(f"/v1/tenants/{tid}/domains/{d1['id']}", headers=admin)
    assert res.status_code == 409 and res.json()["code"] == "primary_domain"
    platform = next(d for d in brand["domains"] if d["kind"] == "platform")
    res = await client.delete(f"/v1/tenants/{tid}/domains/{platform['id']}", headers=admin)
    assert res.status_code == 409 and res.json()["code"] == "platform_domain"
    res = await client.delete(f"/v1/tenants/{tid}/domains/{d2['id']}", headers=admin)
    assert res.status_code == 200 and d2["domain"] not in [d["domain"] for d in res.json()]


# ------------------------------------------------------------------ pricing --
async def test_brand_markup_changes_storefront_prices(client, as_user):
    admin = as_user(BRAND_ADMIN)
    before = saver_total((await search(client, STOREFRONT)).json())
    res = await client.post(f"/v1/tenants/{DEMO}/pricing-rules", headers=admin, json={
        "kind": "markup", "name": "Summer markup", "percent": "20", "priority": 1})
    assert res.status_code == 201, res.json()
    rule = next(r for r in res.json() if r["name"] == "Summer markup")
    assert rule["currency"] == "EUR" and rule["in_force"]
    try:
        assert saver_total((await search(client, STOREFRONT)).json()) > before
    finally:
        res = await client.delete(f"/v1/tenants/{DEMO}/pricing-rules/{rule['id']}", headers=admin)
        assert res.status_code == 200
    assert saver_total((await search(client, STOREFRONT)).json()) == before
    res = await client.post(f"/v1/tenants/{DEMO}/pricing-rules", headers=admin, json={
        "kind": "commission", "name": "x", "percent": "1"})
    assert res.status_code == 422
    res = await client.post(f"/v1/tenants/{PLATFORM}/pricing-rules", headers=admin, json={
        "kind": "markup", "name": "Not mine", "percent": "1"})
    assert res.status_code == 403


# -------------------------------------------------------------------- users --
async def test_brand_users_and_brand_scoped_bookings(client, as_user):
    admin = as_user(BRAND_ADMIN)
    email = f"staff-{uuid.uuid4().hex[:8]}@demo.test"
    res = await client.post(f"/v1/tenants/{DEMO}/users", headers=admin | {"Idempotency-Key": key()},
                            json={"email": email, "full_name": "Desk Staff", "role_code": "tenant_staff"})
    assert res.status_code == 201, res.json()
    staff = res.json()
    assert staff["roles"] == ["tenant_staff"] and staff["status"] == "invited"
    res = await client.post(f"/v1/tenants/{DEMO}/users", headers=admin | {"Idempotency-Key": key()},
                            json={"email": CUSTOMER, "full_name": "Someone", "role_code": "tenant_staff"})
    assert res.status_code == 409 and res.json()["code"] == "email_taken"

    me = (await client.get("/v1/me", headers=admin)).json()
    res = await client.post(f"/v1/tenants/{DEMO}/users/{me['id']}/suspend", headers=admin)
    assert res.status_code == 403
    res = await client.post(f"/v1/tenants/{DEMO}/users/{staff['user_id']}/suspend", headers=admin)
    assert res.status_code == 200 and res.json()["status"] == "suspended"
    res = await client.post(f"/v1/tenants/{DEMO}/users/{staff['user_id']}/reactivate", headers=admin)
    assert res.status_code == 200 and res.json()["status"] == "invited"

    # The brand admin sees only the brand's bookings.
    res = await client.get("/v1/admin/bookings", headers=admin, params={"limit": 200})
    assert res.status_code == 200
    assert res.json() and all(b["sales_channel"] == "white_label" for b in res.json())

    res = await client.get(f"/v1/tenants/{DEMO}/reports/sales", headers=admin, params={"group_by": "route"})
    assert res.status_code == 200
    res = await client.get(f"/v1/tenants/{DEMO}/reports/sales", headers=admin, params={"format": "csv"})
    assert res.status_code == 200 and res.text.startswith("key,label,currency")


# ------------------------------------------------------------------ billing --
async def test_subscription_bills_posting_and_payment(client, as_user):
    brand = await new_brand(client, as_user, plan="growth")
    tid = brand["id"]
    last_month_end = date.today().replace(day=1) - timedelta(days=1)
    month = f"{last_month_end:%Y-%m}"
    # Pretend the brand has been on Growth since before last month (and on Starter before that, with a trial).
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text(
            "update public.tenant_subscriptions set starts_on = :s where tenant_id = :t"),
            {"s": last_month_end.replace(day=1) - timedelta(days=40), "t": tid})

    staff, finance = as_user(B2B), as_user(FINANCE)
    res = await client.post("/v1/admin/tenant-bills/run", headers=staff, json={"month": month, "tenant_id": tid})
    assert res.status_code == 403
    res = await client.post("/v1/admin/tenant-bills/run", headers=finance,
                            json={"month": f"{date.today():%Y-%m}", "tenant_id": tid})
    assert res.status_code == 422 and res.json()["code"] == "month_not_ended"
    res = await client.post("/v1/admin/tenant-bills/run", headers=finance, json={"month": month, "tenant_id": tid})
    assert res.status_code == 201, res.json()
    [bill] = res.json()
    assert bill["bill_number"].startswith("SUB-") and bill["currency"] == "EUR"
    assert D(bill["subscription_fee"]) == D("499.00") and D(bill["total"]) == D("499.00") and bill["status"] == "open"
    res = await client.post("/v1/admin/tenant-bills/run", headers=finance, json={"month": month, "tenant_id": tid})
    assert res.json() == []                                       # one bill per brand and month

    async with runtime().db.engine.connect() as conn:
        rows = (await conn.execute(text(
            """select a.code, a.owner_id, e.amount from public.ledger_entries e
               join public.ledger_transactions t on t.id = e.transaction_id
               join public.ledger_accounts a on a.id = e.account_id
               where t.external_ref = :r"""), {"r": f"tenant_bill:{bill['id']}"})).all()
    assert {(r.code, str(r.owner_id) if r.owner_id else None, r.amount) for r in rows} == {
        ("tenant_receivable", tid, D("499.00")), ("subscription_revenue", None, D("-499.00"))}
    with pytest.raises(Exception, match="only be marked paid"):
        async with runtime().db.engine.begin() as conn:
            await conn.execute(text("update public.tenant_bills set total = 0 where id = :id"), {"id": bill["id"]})

    res = await client.post(f"/v1/admin/tenant-bills/{bill['id']}/paid", headers=finance, json={"reference": "BACS-1"})
    assert res.status_code == 200 and res.json()["status"] == "paid"
    res = await client.post(f"/v1/admin/tenant-bills/{bill['id']}/paid", headers=finance, json={"reference": "BACS-1"})
    assert res.status_code == 409
    res = await client.post("/v1/admin/reconciliation/runs", headers=finance)
    assert res.status_code == 201 and res.json()["status"] == "ok", res.json()

    # Plan change: the old subscription ends yesterday, the new one starts today.
    res = await client.put(f"/v1/admin/tenants/{tid}/subscription", headers=staff, json={"plan_code": "starter"})
    assert res.status_code == 200 and res.json()["plan_code"] == "starter"
    res = await client.get(f"/v1/tenants/{tid}/subscription", headers=staff)
    assert [s["plan_code"] for s in res.json()] == ["starter", "growth"] and res.json()[1]["ends_on"]

    # Brands see their own bills only.
    demo_bills = await client.get(f"/v1/tenants/{DEMO}/bills", headers=as_user(BRAND_ADMIN))
    assert demo_bills.status_code == 200 and all(b["tenant_id"] == DEMO for b in demo_bills.json())
    res = await client.get(f"/v1/tenants/{DEMO}/bills/{bill['id']}", headers=as_user(BRAND_ADMIN))
    assert res.status_code == 404
    res = await client.get("/v1/admin/tenant-bills", headers=finance, params={"tenant_id": tid, "format": "csv"})
    assert res.status_code == 200 and bill["bill_number"] in res.text


# ---------------------------------------------------------------- gaps --
async def test_overdue_bill_reminders_suspension_and_pdf(client, as_user):
    from app.modules.whitelabel.billing import bill_dunning

    brand = await new_brand(client, as_user, plan="growth")
    tid, staff, finance = brand["id"], as_user(B2B), as_user(FINANCE)
    last_month_end = date.today().replace(day=1) - timedelta(days=1)
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("update public.tenant_subscriptions set starts_on = :s where tenant_id = :t"),
                           {"s": last_month_end.replace(day=1) - timedelta(days=40), "t": tid})
    assert (await client.post(f"/v1/admin/tenants/{tid}/activate", headers=staff)).status_code == 200
    [bill] = (await client.post("/v1/admin/tenant-bills/run", headers=finance,
                                json={"month": f"{last_month_end:%Y-%m}", "tenant_id": tid})).json()
    due = date.fromisoformat(bill["due_date"])

    # The bill as a PDF, for staff and for the brand.
    res = await client.get(f"/v1/admin/tenant-bills/{bill['id']}/pdf", headers=finance)
    assert res.status_code == 200 and res.headers["content-type"] == "application/pdf"
    assert res.content.startswith(b"%PDF-") and bill["bill_number"].encode() in res.content
    res = await client.get(f"/v1/tenants/{tid}/bills/{bill['id']}/pdf", headers=staff)
    assert res.status_code == 200 and b"SUBSCRIPTION BILL" in res.content
    res = await client.get(f"/v1/tenants/{DEMO}/bills/{bill['id']}/pdf", headers=as_user(BRAND_ADMIN))
    assert res.status_code == 404

    async def reminders() -> int:
        async with runtime().db.engine.connect() as conn:
            return (await conn.execute(text(
                "select count(*) from public.notifications_outbox where template = 'tenant_bill_overdue' "
                "and payload ->> 'bill_number' = :n"), {"n": bill["bill_number"]})).scalar_one()

    assert await bill_dunning((due + timedelta(days=1)).isoformat(), tid) == "1 reminders, 0 suspended"
    await bill_dunning((due + timedelta(days=1)).isoformat(), tid)          # re-run: the email is de-duplicated
    assert await reminders() == 1
    await bill_dunning((due + timedelta(days=5)).isoformat(), tid)          # not a reminder day
    assert await reminders() == 1
    assert await bill_dunning((due + timedelta(days=31)).isoformat(), tid) == "0 reminders, 1 suspended"
    detail = (await client.get(f"/v1/tenants/{tid}", headers=staff)).json()
    assert detail["status"] == "suspended" and bill["bill_number"] in detail["status_reason"]

    # Paying lifts a suspension we imposed for non-payment.
    async with runtime().db.engine.begin() as conn:   # make the bill look 31 days overdue for real
        await conn.execute(text("alter table public.tenant_bills disable trigger user"))
        await conn.execute(text("update public.tenant_bills set issue_date = current_date - 45, due_date = current_date - 31 where id = :id"),
                           {"id": bill["id"]})
        await conn.execute(text("alter table public.tenant_bills enable trigger user"))
    res = await client.post(f"/v1/admin/tenant-bills/{bill['id']}/paid", headers=finance, json={"reference": "LATE-1"})
    assert res.status_code == 200
    assert (await client.get(f"/v1/tenants/{tid}", headers=staff)).json()["status"] == "active"


async def test_certificate_status_and_brand_supplier_choice(client, as_user):
    brand = await new_brand(client, as_user)
    tid, staff = brand["id"], as_user(B2B)
    good = f"shop.{brand['code']}.test"
    d = (await client.post(f"/v1/tenants/{tid}/domains", headers=staff, json={"domain": good})).json()
    assert d["certificate"] == "not_applicable"
    res = await client.post(f"/v1/tenants/{tid}/domains/{d['id']}/certificate", headers=staff)
    assert res.status_code == 409 and res.json()["code"] == "not_verified"
    d = (await client.post(f"/v1/tenants/{tid}/domains/{d['id']}/verify", headers=staff)).json()
    assert d["status"] == "verified" and d["certificate"] == "waiting"
    d = (await client.post(f"/v1/tenants/{tid}/domains/{d['id']}/certificate", headers=staff)).json()
    assert d["certificate"] == "active" and d["certificate_issuer"] == "Mock CA" and d["certificate_expires_at"]
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("update public.tenant_domains set cert_expires_at = now() + interval '3 days' "
                                "where id = :id"), {"id": d["id"]})
    [d] = [x for x in (await client.get(f"/v1/tenants/{tid}/domains", headers=staff)).json() if x["id"] == d["id"]]
    assert d["certificate"] == "expiring"

    # Suppliers: the brand sees the platform-approved ones and can re-order them, but not switch off the last one.
    rows = (await client.get(f"/v1/tenants/{tid}/suppliers", headers=staff)).json()
    mock = next(r for r in rows if r["code"] == "mock")
    assert mock["enabled"] and not mock["customised"] and not mock["locked"]
    url = f"/v1/tenants/{tid}/suppliers/{mock['provider_id']}"
    res = await client.put(url, headers=staff, json={"enabled": True, "priority": 5})
    assert res.status_code == 200 and res.json()["priority"] == 5 and res.json()["customised"]
    res = await client.put(url, headers=staff, json={"enabled": False})
    assert res.status_code == 409 and res.json()["code"] == "last_supplier"
    res = await client.put(url, headers=as_user(BRAND_ADMIN), json={"enabled": True})
    assert res.status_code == 403                                             # another brand's admin
    # A setting made by platform staff locks the supplier for the brand.
    res = await client.put(f"/v1/admin/providers/{mock['provider_id']}/settings",
                           headers=as_user("admin@flyzenia.local"), json={"scope_type": "tenant", "scope_value": tid, "is_enabled": True, "priority": 7})
    assert res.status_code == 200, res.json()
    res = await client.put(url, headers=staff, json={"enabled": True, "priority": 3})
    assert res.status_code == 409 and res.json()["code"] == "set_by_platform"
    assert next(r for r in (await client.get(f"/v1/tenants/{tid}/suppliers", headers=staff)).json()
                if r["code"] == "mock")["locked"]
