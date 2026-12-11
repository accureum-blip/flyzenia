"""Phase 8 units: subscription bill computation, domain rules, logo sniffing, storefront currency choice."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from starlette.requests import Request

from app.core.errors import Unprocessable
from app.modules.sales.context import _currency
from app.modules.whitelabel import brands, domains
from app.modules.whitelabel.billing import Sale, Sub, compute_bill, month_bounds

D = Decimal
FIRST, LAST = month_bounds("2026-06")      # 30 days
FX = {("GBP", "EUR"): D("1.2"), ("USD", "EUR"): D("0.9")}


def sub(starts: date, *, fee="300", included=2, booking_fee="1.50", pct="1", trial: date | None = None,
        ends: date | None = None, currency="EUR") -> Sub:
    return Sub(id=uuid.uuid4(), currency=currency, monthly_fee=D(fee), included_bookings=included,
               booking_fee=D(booking_fee), sales_percent=D(pct), starts_on=starts, trial_ends_on=trial, ends_on=ends)


def sales(*days: int, total="100", currency="EUR") -> list[Sale]:
    return [Sale(day=date(2026, 6, d), currency=currency, total=D(total)) for d in days]


def test_full_month_with_usage_beyond_allowance():
    bill = compute_bill([sub(date(2026, 1, 1))], sales(1, 2, 3, 4) + sales(5, total="50", currency="GBP"),
                        FIRST, LAST, FX)
    assert bill.currency == "EUR" and bill.subscription_fee == D("300.00")
    assert bill.bookings == 5 and bill.billable_bookings == 3 and bill.booking_fees == D("4.50")
    assert bill.sales_volume == D("460.00")            # 4 x 100 EUR + 50 GBP at 1.2
    assert bill.sales_fees == D("4.60")
    assert bill.total == D("309.10")


def test_trial_days_are_free_and_fee_is_prorated():
    # Starts 16 June with a trial to 20 June: pays 10 of 30 days; bookings in the trial are free.
    bill = compute_bill([sub(date(2026, 6, 16), trial=date(2026, 6, 20), included=0)], sales(17, 25),
                        FIRST, LAST, FX)
    assert bill.subscription_fee == D("100.00")
    assert bill.bookings == 2 and bill.billable_bookings == 1 and bill.booking_fees == D("1.50")
    assert bill.lines[0]["billable_days"] == 10


def test_plan_change_mid_month_bills_each_part():
    old = sub(date(2026, 1, 1), fee="300", included=0, booking_fee="2", pct="0", ends=date(2026, 6, 10))
    new = sub(date(2026, 6, 11), fee="600", included=0, booking_fee="1", pct="0")
    bill = compute_bill([new, old], sales(5, 20), FIRST, LAST, FX)
    assert bill.subscription_fee == D("100.00") + D("400.00")
    assert bill.booking_fees == D("3.00") and len(bill.lines) == 2


def test_currency_follows_latest_subscription_and_needs_fx():
    bill = compute_bill([sub(date(2026, 1, 1), currency="USD", fee="100", pct="0", booking_fee="0")], [],
                        FIRST, LAST, FX)
    assert bill.currency == "USD" and bill.total == D("100.00")
    with pytest.raises(Unprocessable):
        compute_bill([sub(date(2026, 1, 1), currency="USD")], sales(3), FIRST, LAST, FX)   # no EUR->USD rate


def test_subscription_outside_the_month_bills_nothing():
    bill = compute_bill([sub(date(2026, 7, 1))], [], FIRST, LAST, FX)
    assert bill.total == 0 and bill.lines == []


@pytest.mark.parametrize("raw, expected", [
    ("Book.Example.com", "book.example.com"),
    ("https://travel.example.co.uk/path", "travel.example.co.uk"),
    ("shop.example.com.", "shop.example.com"),
])
def test_normalise_domains(raw, expected):
    assert domains.normalise(raw) == expected


@pytest.mark.parametrize("raw", ["localhost", "exa mple.com", "-bad.example.com", "example", "a..b.com"])
def test_invalid_domains(raw):
    with pytest.raises(Unprocessable):
        domains.normalise(raw)


async def test_mock_dns_accepts_only_local_names():
    assert await domains.check_record("book.brand.test", "abc") is None
    assert "not found" in (await domains.check_record("book.example.com", "abc") or "")
    assert domains.txt_name("a.example.com") == "_flyzenia-verify.a.example.com"
    assert domains.txt_value("t0k") == "flyzenia-verify=t0k"


def test_logo_sniffing():
    assert brands.sniff_image(b"\x89PNG\r\n\x1a\n...") == ("image/png", "png")
    assert brands.sniff_image(b"RIFF\x00\x00\x00\x00WEBPVP8 ")[0] == "image/webp"
    with pytest.raises(Unprocessable):
        brands.sniff_image(b"<svg xmlns='http://www.w3.org/2000/svg'/>")


def _request(currency: str | None) -> Request:
    headers = [(b"x-currency", currency.encode())] if currency else []
    return Request({"type": "http", "headers": headers})


def test_storefront_currency_choice():
    assert _currency(_request("gbp"), "EUR", ["EUR", "GBP"]) == "GBP"
    assert _currency(_request("JPY"), "EUR", ["EUR", "GBP"]) == "EUR"
    assert _currency(_request(None), "EUR", ["EUR", "GBP"]) == "EUR"
    assert _currency(_request("GBP"), "EUR", None) == "EUR"
