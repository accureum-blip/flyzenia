"""ECB feed parsing and the refresh plan (which pairs change, which are held back)."""

from datetime import date
from decimal import Decimal

import pytest

from app.modules.pricing.fx_feed import EcbRates, FeedUnavailable, parse_ecb, plan

ECB_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
  <gesmes:subject>Reference rates</gesmes:subject>
  <Cube><Cube time="2026-12-10">
    <Cube currency="USD" rate="1.0850"/><Cube currency="GBP" rate="0.8600"/><Cube currency="INR" rate="91.20"/>
  </Cube></Cube>
</gesmes:Envelope>"""


def test_parse_ecb_and_crosses():
    rates = parse_ecb(ECB_XML)
    assert rates.as_of == date(2026, 12, 10)
    assert rates.per_eur == {"EUR": 1, "USD": Decimal("1.0850"), "GBP": Decimal("0.8600"), "INR": Decimal("91.20")}
    assert rates.cross("EUR", "USD") == Decimal("1.0850000000")
    assert rates.cross("USD", "EUR") == Decimal("0.9216589862")
    assert rates.cross("GBP", "INR") == Decimal("106.0465116279")
    assert rates.cross("USD", "AED") is None


@pytest.mark.parametrize("body", [b"not xml", b"<Envelope/>", b'<!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>'])
def test_unusable_feed(body):
    with pytest.raises(FeedUnavailable):
        parse_ecb(body)


def test_plan():
    rates = EcbRates(as_of=date(2026, 12, 10), per_eur={"EUR": Decimal(1), "USD": Decimal("1.0850"),
                                                        "INR": Decimal("120")})
    p = plan({("EUR", "USD"): Decimal("1.0870"),        # small move: updated
              ("USD", "EUR"): Decimal("0.9216589862"),  # same: unchanged
              ("USD", "INR"): Decimal("84"),            # +31%: held back
              ("EUR", "INR"): None,                     # new pair (sold currency): added
              ("USD", "AED"): Decimal("3.67")},         # not quoted by the ECB
             rates, max_change_pct=15)
    assert p.inserts == [("EUR", "INR", Decimal("120.0000000000")), ("EUR", "USD", Decimal("1.0850000000"))]
    assert p.unchanged == 1
    assert [(h.pair, h.change_pct) for h in p.held_back] == [("USD/INR", 31.67)]
    assert p.unsupported == ["USD/AED"]
