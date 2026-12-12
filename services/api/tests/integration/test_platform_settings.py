"""Platform settings: main storefront settings, exchange rates and the read-only deployment configuration."""

import pytest
from sqlalchemy import text

from app.core.runtime import runtime

pytestmark = pytest.mark.integration

ADMIN = "admin@flyzenia.local"  # super_admin: platform.settings_manage
B2B = "b2b@flyzenia.local"
CUSTOMER = "customer@flyzenia.local"


@pytest.fixture
async def restore():
    async with runtime().db.engine.connect() as conn:
        before = (await conn.execute(text(
            """select t.name, t.default_locale, t.default_currency, s.currencies, s.products, s.customer_signup
               from public.tenants t join public.tenant_settings s on s.tenant_id = t.id
               where t.kind = 'platform'"""))).one()
    yield
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("delete from public.fx_rates where source = 'manual' and (base = 'CHF' or quote = 'CHF' "
                                "or (base = 'EUR' and quote = 'USD') or (base = 'USD' and quote = 'EUR'))"))
        await conn.execute(text(
            """update public.tenants set name = :n, default_locale = :l, default_currency = :c where kind = 'platform'"""),
            {"n": before.name, "l": before.default_locale, "c": before.default_currency})
        await conn.execute(text(
            """update public.tenant_settings set currencies = :cur, products = :p, customer_signup = :s
               where tenant_id = (select id from public.tenants where kind = 'platform')"""),
            {"cur": before.currencies, "p": before.products, "s": before.customer_signup})


async def test_read_settings(client, as_user):
    res = await client.get("/v1/admin/settings", headers=as_user(ADMIN))
    assert res.status_code == 200, res.json()
    data = res.json()
    assert data["platform"]["default_currency"] in data["platform"]["currencies"]
    assert data["platform"]["domains"]
    pairs = {(r["base"], r["quote"]) for r in data["fx_rates"]}
    assert ("USD", "EUR") in pairs and len(pairs) == len(data["fx_rates"])  # one current rate per pair
    keys = {i["key"] for i in data["system"]["items"]}
    assert {"require_mfa_for_staff", "smtp", "pii_encryption_key"} <= keys
    assert "ZGV2" not in res.text  # never a secret value

    for who in (B2B, CUSTOMER):
        assert (await client.get("/v1/admin/settings", headers=as_user(who))).status_code == 403


async def test_update_storefront_settings(client, as_user, restore):
    admin = as_user(ADMIN)
    current = (await client.get("/v1/admin/settings", headers=admin)).json()["platform"]
    body = {"name": "Flyzenia Travel", "default_locale": "en-GB", "default_currency": "USD",
            "currencies": ["USD", "EUR"], "products": ["flights"], "customer_signup": False}
    res = await client.put("/v1/admin/settings/platform", headers=admin, json=body)
    assert res.status_code == 200, res.json()
    p = res.json()["platform"]
    assert (p["name"], p["default_locale"], p["currencies"], p["customer_signup"]) == \
           ("Flyzenia Travel", "en-GB", ["USD", "EUR"], False)
    assert p["updated_by_name"]

    # A selling currency without exchange rates is refused.
    res = await client.put("/v1/admin/settings/platform", headers=admin, json=body | {"currencies": ["USD", "CHF"]})
    assert res.status_code == 422 and res.json()["code"] == "fx_missing"
    assert (await client.put("/v1/admin/settings/platform", headers=as_user(B2B), json=body)).status_code == 403

    logs = (await client.get("/v1/admin/audit-logs", headers=admin, params={"resource_type": "tenant"})).json()
    assert {"platform.settings_updated", "tenant.settings_updated"} <= {e["action"] for e in logs}
    assert current["name"] != "Flyzenia Travel"


async def test_fx_rates(client, as_user, restore):
    admin = as_user(ADMIN)
    res = await client.put("/v1/admin/settings/fx-rates", headers=admin,
                           json={"base": "EUR", "quote": "USD", "rate": "1.1000"})
    assert res.status_code == 200, res.json()
    rates = {(r["base"], r["quote"]): r for r in res.json()["fx_rates"]}
    assert rates[("EUR", "USD")]["rate"] == "1.1000000000" and rates[("EUR", "USD")]["source"] == "manual"
    assert rates[("EUR", "USD")]["previous_rate"] is not None
    assert rates[("USD", "EUR")]["rate"] == "0.9090909091"

    # New currency pairs can be added; after that CHF may be sold.
    for base, quote in (("USD", "CHF"), ("EUR", "CHF"), ("GBP", "CHF")):
        res = await client.put("/v1/admin/settings/fx-rates", headers=admin,
                               json={"base": base, "quote": quote, "rate": "0.9"})
        assert res.status_code == 200
    res = await client.put("/v1/admin/settings/platform", headers=admin, json={
        "name": "Flyzenia", "default_locale": "en", "default_currency": "USD",
        "currencies": ["USD", "EUR", "GBP", "CHF"], "products": ["flights"], "customer_signup": True})
    assert res.status_code == 200, res.json()

    bad = await client.put("/v1/admin/settings/fx-rates", headers=admin, json={"base": "EUR", "quote": "EUR", "rate": "1"})
    assert bad.status_code == 422
    assert (await client.put("/v1/admin/settings/fx-rates", headers=as_user(B2B),
                             json={"base": "EUR", "quote": "USD", "rate": "2"})).status_code == 403


async def test_fx_feed_refresh(client, as_user, monkeypatch):
    from datetime import date
    from decimal import Decimal

    from app.core.config import get_settings
    from app.modules.pricing import fx_feed

    # A feed close to the dev rates, with INR jumping 40% (held back) and a pair the ECB does not quote.
    feed = fx_feed.EcbRates(as_of=date(2026, 12, 10), per_eur={
        "EUR": Decimal(1), "USD": Decimal("1.0860"), "GBP": Decimal("0.8580"), "INR": Decimal("128.0")})

    async def fake_fetch() -> fx_feed.EcbRates:
        return feed

    monkeypatch.setattr(fx_feed, "fetch_ecb", fake_fetch)
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("insert into public.fx_rates (base, quote, rate, source) values ('USD', 'AED', 3.67, 'manual')"))
    admin = as_user(ADMIN)
    try:
        res = await client.post("/v1/admin/settings/fx-rates/refresh", headers=admin)
        assert res.status_code == 200, res.json()
        out = res.json()
        assert out["as_of"] == "2026-12-10" and out["source"] == "ecb"
        assert {"EUR/USD", "USD/EUR", "GBP/USD", "EUR/GBP"} <= set(out["updated"])
        assert {h["pair"] for h in out["held_back"]} == {"USD/INR", "INR/USD"}
        assert "USD/AED" in out["unsupported"]

        rates = {(r["base"], r["quote"]): r for r in (await client.get("/v1/admin/settings", headers=admin)).json()["fx_rates"]}
        assert rates[("EUR", "USD")]["rate"] == "1.0860000000" and rates[("EUR", "USD")]["source"] == "ecb:2026-12-10"
        assert rates[("USD", "INR")]["source"] != "ecb:2026-12-10"  # held back: old rate stays in force

        again = (await client.post("/v1/admin/settings/fx-rates/refresh", headers=admin)).json()
        assert again["updated"] == [] and again["unchanged"] == len(out["updated"])

        assert (await client.post("/v1/admin/settings/fx-rates/refresh", headers=as_user(B2B))).status_code == 403
        monkeypatch.setattr(get_settings(), "fx_feed", "off")
        res = await client.post("/v1/admin/settings/fx-rates/refresh", headers=admin)
        assert res.status_code == 503 and res.json()["code"] == "fx_feed_unavailable"
    finally:
        async with runtime().db.engine.begin() as conn:
            await conn.execute(text("delete from public.fx_rates where source like 'ecb:%' "
                                    "or (base = 'USD' and quote = 'AED')"))
