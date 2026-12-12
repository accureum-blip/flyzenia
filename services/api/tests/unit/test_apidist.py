"""Phase 9 units: API keys, address allowlists, webhook signatures and URL rules, API bill computation, the split
OpenAPI documents."""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.core.config import get_settings
from app.core.errors import Unprocessable
from app.modules.apidist import docs, webhooks
from app.modules.apidist.auth import KEY_RE, generate_key, hash_key, ip_allowed
from app.modules.apidist.billing import ApiSub, compute_api_bill
from app.modules.apidist.schemas import ApiClientCreate
from app.modules.whitelabel.billing import month_bounds

D = Decimal
FIRST, LAST = month_bounds("2026-06")      # 30 days


# --------------------------------------------------------------------- keys --
def test_generated_keys_match_the_format_and_hash():
    key, prefix, digest = generate_key()
    m = KEY_RE.match(key)
    assert m is not None and m.group(1) == prefix and len(prefix) == 16
    assert digest == hash_key(key) and len(digest) == 64
    assert generate_key()[0] != key


def test_seeded_development_key_matches_the_pattern():
    assert KEY_RE.match("fz_live_skyline1_DevOnlyKeyDoNotUseInProduction00000001")
    for bad in ("fz_live_SKYLINE1_DevOnlyKeyDoNotUseInProduction00000001", "fz_live_skyline1_short",
                "Bearer fz_live_skyline1_DevOnlyKeyDoNotUseInProduction00000001", ""):
        assert KEY_RE.match(bad) is None


def test_ip_allowlist():
    assert ip_allowed("203.0.113.9", None) and ip_allowed("203.0.113.9", [])
    assert ip_allowed("203.0.113.9", ["203.0.113.0/24"])
    assert not ip_allowed("198.51.100.1", ["203.0.113.0/24", "2001:db8::/32"])
    assert ip_allowed("2001:db8::5", ["203.0.113.0/24", "2001:db8::/32"])
    assert not ip_allowed(None, ["203.0.113.0/24"]) and not ip_allowed("not-an-ip", ["203.0.113.0/24"])


def test_client_networks_are_normalised_and_checked():
    c = ApiClientCreate(partner_id=uuid.uuid4(), name="Shop", contact_email="a@b.test", plan_code="api-basic",
                        allowed_ips=["203.0.113.7", "10.1.2.3/8"])
    assert c.allowed_ips == ["203.0.113.7/32", "10.0.0.0/8"]
    with pytest.raises(ValueError):
        ApiClientCreate(partner_id=uuid.uuid4(), name="Shop", contact_email="a@b.test", plan_code="api-basic",
                        allowed_ips=["somewhere"])


# ----------------------------------------------------------------- webhooks --
def test_signature_round_trip_and_tampering():
    body = b'{"id":"e1","type":"booking.ticketed"}'
    header = webhooks.signature("whsec_test", 1_800_000_000, body)
    assert header.startswith("t=1800000000,v1=")
    assert webhooks.verify_signature("whsec_test", header, body, now=1_800_000_100)
    assert not webhooks.verify_signature("whsec_other", header, body, now=1_800_000_100)
    assert not webhooks.verify_signature("whsec_test", header, body + b" ", now=1_800_000_100)
    assert not webhooks.verify_signature("whsec_test", header, body, now=1_800_000_400)   # too old
    assert not webhooks.verify_signature("whsec_test", "garbage", body)


def test_webhook_urls_locally_and_in_production(monkeypatch):
    assert webhooks.check_url("http://127.0.0.1:9000/hook") == "http://127.0.0.1:9000/hook"
    with pytest.raises(Unprocessable):
        webhooks.check_url("ftp://example.com/x")
    with pytest.raises(Unprocessable):
        webhooks.check_url("https://user:pw@example.com/x")

    monkeypatch.setattr(get_settings(), "environment", "production")
    assert webhooks.check_url("https://hooks.example.com/flyzenia") == "https://hooks.example.com/flyzenia"
    for bad in ("http://hooks.example.com/x", "https://localhost/x", "https://10.0.0.5/x", "https://169.254.169.254/x",
                "https://printer.local/x", "https://[::1]/x"):
        with pytest.raises(Unprocessable):
            webhooks.check_url(bad)


# -------------------------------------------------------------------- bills --
def sub(starts: date, *, fee="300", included=3000, over="2.00", booking_fee="1.00", ends: date | None = None,
        currency="GBP") -> ApiSub:
    return ApiSub(id=uuid.uuid4(), currency=currency, monthly_fee=D(fee), included_requests=included,
                  overage_per_1000=D(over), booking_fee=D(booking_fee), starts_on=starts, ends_on=ends)


def test_full_month_with_overage_and_bookings():
    usage = {date(2026, 6, d): 200 for d in range(1, 31)}      # 6,000 requests
    bill = compute_api_bill([sub(date(2026, 1, 1))], usage, [date(2026, 6, 3), date(2026, 6, 20)], FIRST, LAST, {})
    assert bill.currency == "GBP" and bill.subscription_fee == D("300.00")
    assert bill.requests == 6000 and bill.billable_requests == 3000 and bill.request_fees == D("6.00")
    assert bill.bookings == 2 and bill.booking_fees == D("2.00")
    assert bill.total == D("308.00")


def test_mid_month_start_prorates_fee_and_allowance():
    usage = {date(2026, 6, 1): 999, date(2026, 6, 16): 1000, date(2026, 6, 30): 600}
    bill = compute_api_bill([sub(date(2026, 6, 16))], usage, [], FIRST, LAST, {})
    assert bill.subscription_fee == D("150.00")                # 15 of 30 days
    assert bill.requests == 1600                               # before the start is not billed
    assert bill.billable_requests == 100                       # allowance 1,500
    assert bill.request_fees == D("0.20")


def test_plan_change_splits_the_month_and_converts_currency():
    old = sub(date(2026, 1, 1), ends=date(2026, 6, 10), fee="300", currency="EUR", booking_fee="1.00")
    new = sub(date(2026, 6, 11), fee="600", included=0, over="1.00", booking_fee="0.50")
    usage = {date(2026, 6, 5): 500, date(2026, 6, 25): 2000}
    bill = compute_api_bill([new, old], usage, [date(2026, 6, 2), date(2026, 6, 12)], FIRST, LAST,
                            {("EUR", "GBP"): D("0.85")})
    assert bill.currency == "GBP"
    assert bill.subscription_fee == D("85.00") + D("400.00")    # 300 EUR x 0.85 x 10/30 ; 600 x 20/30
    assert bill.billable_requests == 2000 and bill.request_fees == D("2.00")
    assert bill.booking_fees == D("0.85") + D("0.50")
    assert [line["days"] for line in bill.lines] == [10, 20]


def test_missing_exchange_rate_is_refused():
    with pytest.raises(Unprocessable):
        compute_api_bill([sub(date(2026, 1, 1), currency="USD"), sub(date(2026, 6, 15))], {}, [], FIRST, LAST, {})


# --------------------------------------------------------------------- docs --
def test_openapi_documents_are_split():
    full = {"paths": {"/v1/me": {"get": {"$ref": "#/components/schemas/Me"}},
                      "/api/v1/me": {"get": {"$ref": "#/components/schemas/ApiMe"}}},
            "components": {"schemas": {"Me": {}, "ApiMe": {"properties": {"u": {"$ref": "#/components/schemas/Usage"}}},
                                       "Usage": {}, "Unused": {}},
                           "securitySchemes": {"ApiKey": {}}}}
    public = docs.split(full, public=True)
    console = docs.split(full, public=False)
    assert list(public["paths"]) == ["/api/v1/me"] and set(public["components"]["schemas"]) == {"ApiMe", "Usage"}
    assert "securitySchemes" in public["components"]
    assert list(console["paths"]) == ["/v1/me"] and set(console["components"]["schemas"]) == {"Me"}
    assert "securitySchemes" not in console["components"]


def test_sliding_window_weights_the_previous_minute():
    from app.modules.apidist.auth import sliding_count

    assert sliding_count(60, 0, 0) == 60          # at the start of a minute the whole previous minute counts
    assert sliding_count(60, 10, 30) == 40        # half way: half of it
    assert sliding_count(60, 10, 60) == 10        # at the end: none of it
    assert sliding_count(0, 5, 12.5) == 5
