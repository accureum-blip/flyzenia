"""Reseller layer of the pricing engine (Phase 6): upstream markups between platform net and agency markup."""

from decimal import Decimal
from uuid import uuid4

from app.modules.pricing.engine import PriceBreakdown, ResellerTerm, price
from tests.unit.test_pricing_routing import inp, rule

D = Decimal
ROOT, MID = uuid4(), uuid4()


def term(partner, percent="0", fixed="0", per_pax=True, currency="USD"):
    return ResellerTerm(partner_id=partner, relationship_id=uuid4(), terms_id=uuid4(), percent=D(percent),
                        fixed_amount=D(fixed), currency=currency, per_passenger=per_pax)


def test_upstream_markups_stack_root_first_on_the_running_net():
    partner = uuid4()
    rules = [rule(percent="5"), rule("agency_markup", percent="10", partner=partner)]
    plain = price(inp(channel="b2b", partner_id=partner), rules, {})
    p = price(inp(channel="b2b", partner_id=partner,
                  resellers=(term(ROOT, "2"), term(MID, "1", "5"))), rules, {})
    platform_net = plain.total_amount - plain.agency_markup_amount          # 200 + 5 % = 210.00
    root = (platform_net * D("0.02")).quantize(D("0.01"))                  # 4.20
    mid = ((platform_net + root) * D("0.01")).quantize(D("0.01")) + D(10)  # 2.14 + 5 x 2 passengers
    assert [D(r["amount"]) for r in p.reseller_markups] == [root, mid]
    assert [r["partner_id"] for r in p.reseller_markups] == [str(ROOT), str(MID)]
    assert p.reseller_markup_amount == root + mid
    assert p.net_amount == platform_net + root + mid
    # The agency marks up its own (higher) net.
    assert p.agency_markup_amount == (p.net_amount * D("0.10")).quantize(D("0.01"))
    assert p.total_amount == (p.base_amount - p.discount_amount + p.markup_amount + p.fees_amount
                              + p.reseller_markup_amount + p.agency_markup_amount)
    assert p.reseller_markup_for(MID) == mid and p.reseller_markup_for(uuid4()) == 0
    assert p.inputs["reseller_path"] == [str(ROOT), str(MID)]


def test_zero_terms_add_nothing_and_fixed_converts_currency():
    p = price(inp(channel="b2b", partner_id=uuid4(), resellers=(term(ROOT), term(MID, fixed="3", per_pax=False,
                                                                               currency="EUR"))),
              [], {("EUR", "USD"): (D("1.10"), "test")})
    assert len(p.reseller_markups) == 1 and p.reseller_markups[0]["amount"] == "3.30"


def test_breakdown_round_trips_through_json():
    p = price(inp(channel="b2b", partner_id=uuid4(), resellers=(term(ROOT, "2"),)), [], {})
    again = PriceBreakdown.from_json(p.to_json())
    assert again.reseller_markup_amount == p.reseller_markup_amount
    assert again.reseller_markups == p.reseller_markups and again.net_amount == p.net_amount
    # Offers cached before Phase 6 have no reseller fields.
    legacy = {k: v for k, v in p.to_json().items() if not k.startswith("reseller")}
    assert PriceBreakdown.from_json(legacy).reseller_markup_amount == 0


def test_route_and_carrier_overrides_most_specific_wins():
    base = term(ROOT, "2")
    t = ResellerTerm(partner_id=ROOT, relationship_id=uuid4(), terms_id=uuid4(), percent=D("2"), fixed_amount=D(0),
                     currency="USD", per_passenger=True, overrides=(
                         {"destination": "JFK", "markup_percent": "5", "markup_fixed": "0"},
                         {"carrier": "BA", "destination": "JFK", "markup_percent": "7", "markup_fixed": "1"},
                         {"carrier": "QY", "markup_percent": "3", "markup_fixed": "0"}))
    partner = uuid4()
    plain = price(inp(channel="b2b", partner_id=partner, resellers=(base,)), [], {})
    net = plain.base_amount
    jfk = price(inp(channel="b2b", partner_id=partner, carrier="AA", resellers=(t,)), [], {})
    assert D(jfk.reseller_markups[0]["amount"]) == (net * D("0.05")).quantize(D("0.01"))
    assert jfk.reseller_markups[0]["override"]["destination"] == "JFK"
    ba = price(inp(channel="b2b", partner_id=partner, carrier="BA", resellers=(t,)), [], {})
    assert D(ba.reseller_markups[0]["amount"]) == (net * D("0.07")).quantize(D("0.01")) + D(2)   # 1 x 2 passengers
    other = price(inp(channel="b2b", partner_id=partner, carrier="QY", destination="DXB", resellers=(t,)), [], {})
    assert D(other.reseller_markups[0]["amount"]) == (net * D("0.03")).quantize(D("0.01"))
    none = price(inp(channel="b2b", partner_id=partner, carrier="EK", destination="DXB", resellers=(t,)), [], {})
    assert D(none.reseller_markups[0]["amount"]) == D(plain.reseller_markups[0]["amount"])
    assert "override" not in none.reseller_markups[0]
