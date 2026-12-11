from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.core.money import round_money
from app.modules.pricing.engine import PricingInput, PricingRule, price, select_rule
from app.modules.provider_routing.service import decide

TENANT = uuid4()
OTHER_TENANT = uuid4()
NOW = datetime.now(UTC)


def rule(kind="markup", *, channel=None, tenant=None, percent="0", fixed="0", currency="USD", per_pax=False,
         priority=100, conditions=None, age_days=0, name=None, profile=None, partner=None):
    return PricingRule(id=uuid4(), name=name or f"{kind}-{channel}-{tenant}", kind=kind, sales_channel=channel,
                       tenant_id=tenant, conditions=conditions or {}, percent=Decimal(percent),
                       fixed_amount=Decimal(fixed), currency=currency, per_passenger=per_pax, priority=priority,
                       effective_from=NOW - timedelta(days=age_days), pricing_profile_id=profile,
                       partner_id=partner)


def inp(**kw):
    base = dict(supplier_amount=Decimal("200.00"), supplier_taxes=Decimal("30.51"), supplier_currency="USD",
                selling_currency="USD", passengers=2, channel="b2c", tenant_id=TENANT, origin="LHR",
                destination="JFK", provider_code="mock", cabin="economy")
    return PricingInput(**{**base, **kw})


def test_most_specific_rule_wins():
    rules = [rule(name="global", percent="5"), rule(name="channel", channel="b2c", percent="6"),
             rule(name="tenant", tenant=TENANT, percent="8"), rule(name="other", tenant=OTHER_TENANT, percent="9")]
    assert select_rule(rules, "markup", inp()).name == "tenant"
    assert select_rule(rules[:2], "markup", inp()).name == "channel"
    assert select_rule(rules[:2], "markup", inp(channel="white_label")).name == "global"


def test_priority_then_recency_break_ties():
    rules = [rule(name="old", priority=10, age_days=5), rule(name="new", priority=10, age_days=1),
             rule(name="low", priority=50)]
    assert select_rule(rules, "markup", inp()).name == "new"


def test_conditions_must_all_match():
    r = rule(conditions={"origin": "LHR", "destination": "CDG"}, percent="3")
    assert select_rule([r], "markup", inp()) is None
    assert select_rule([r], "markup", inp(destination="CDG")) is r


def test_price_components_and_exact_total():
    rules = [rule(percent="5"), rule("service_fee", fixed="7", currency="EUR", per_pax=True)]
    fx = {("USD", "EUR"): (Decimal("0.92"), "test")}
    p = price(inp(selling_currency="EUR"), rules, fx)
    assert p.base_amount == Decimal("184.00")            # 200 USD * 0.92
    assert p.markup_amount == Decimal("9.20")            # 5 %
    assert p.fees_amount == Decimal("14.00")             # 7 EUR x 2 passengers
    assert p.total_amount == p.base_amount + p.markup_amount + p.fees_amount
    assert [r["kind"] for r in p.applied_rules] == ["markup", "service_fee"]
    assert p.inputs["engine"] == "pricing-v3"


def test_missing_fx_rate_is_an_error():
    with pytest.raises(LookupError):
        price(inp(selling_currency="GBP"), [], {})


def test_rounding_uses_currency_minor_units():
    assert round_money(Decimal("10.005"), "USD") == Decimal("10.01")
    assert round_money(Decimal("1234.5"), "JPY") == Decimal("1235")


def test_routing_disabled_anywhere_wins_and_specific_priority_applies():
    channel_on = {"scope_type": "channel", "is_enabled": True, "priority": 10}
    tenant_on = {"scope_type": "tenant", "is_enabled": True, "priority": 3}
    tenant_off = {"scope_type": "tenant", "is_enabled": False, "priority": 1}
    assert decide([channel_on]) == (True, 10)
    assert decide([channel_on, tenant_on]) == (True, 3)
    assert decide([channel_on, tenant_off]) == (False, 0)
    assert decide([]) == (False, 0)  # opt-in: no applicable setting means not routed


PROFILE = uuid4()
PARTNER = uuid4()


def test_profile_and_partner_rules_outrank_tenant_rules():
    rules = [rule(name="tenant", tenant=TENANT, percent="8"), rule(name="profile", profile=PROFILE, percent="3"),
             rule(name="other-profile", profile=uuid4(), percent="1")]
    b2b = inp(channel="b2b", partner_id=PARTNER, pricing_profile_id=PROFILE)
    assert select_rule(rules, "markup", b2b).name == "profile"
    assert select_rule(rules, "markup", inp()).name == "tenant"           # no profile: profile rules don't apply
    assert select_rule(rules, "markup", inp(pricing_profile_id=uuid4())).name == "tenant"


def test_partner_only_kinds_need_a_partner():
    rules = [rule("commission", percent="1.5"), rule("negotiated_discount", percent="1"),
             rule("agency_markup", partner=PARTNER, fixed="15")]
    for kind in ("commission", "negotiated_discount", "agency_markup"):
        assert select_rule(rules, kind, inp()) is None
    assert select_rule(rules, "agency_markup", inp(partner_id=uuid4())) is None  # someone else's markup
    assert select_rule(rules, "agency_markup", inp(partner_id=PARTNER)) is not None


def test_carrier_and_fare_brand_conditions():
    r = rule(conditions={"carrier": "BA", "fare_brand": "Basic"}, percent="2")
    assert select_rule([r], "markup", inp(carrier="BA", fare_brand="Basic")) is r
    assert select_rule([r], "markup", inp(carrier="VS", fare_brand="Basic")) is None


def test_b2b_breakdown_discount_markup_net_agency_commission():
    rules = [rule("negotiated_discount", percent="1", profile=PROFILE),
             rule("markup", percent="3", profile=PROFILE),
             rule("service_fee", fixed="5", per_pax=True),
             rule("agency_markup", fixed="15", per_pax=True, partner=PARTNER),
             rule("commission", percent="1.5", profile=PROFILE)]
    p = price(inp(channel="b2b", partner_id=PARTNER, pricing_profile_id=PROFILE), rules, {})
    assert p.base_amount == Decimal("200.00")
    assert p.discount_amount == Decimal("2.00")          # 1 % of base
    assert p.markup_amount == Decimal("5.94")            # 3 % of (base - discount) = 198 * 0.03
    assert p.fees_amount == Decimal("10.00")
    assert p.net_amount == Decimal("213.94")             # 198 + 5.94 + 10
    assert p.agency_markup_amount == Decimal("30.00")    # 15 x 2 passengers
    assert p.total_amount == Decimal("243.94")
    assert p.commission_amount == Decimal("2.97")        # 1.5 % of 198
    assert [r["kind"] for r in p.applied_rules] == ["negotiated_discount", "markup", "service_fee",
                                                   "agency_markup", "commission"]
    again = type(p).from_json(p.to_json())
    assert again == p and again.net_amount == p.net_amount


def test_old_snapshots_without_partner_fields_still_load():
    p = price(inp(), [rule(percent="5")], {})
    legacy = {k: v for k, v in p.to_json().items() if k not in ("discount_amount", "agency_markup_amount")}
    again = type(p).from_json(legacy)
    assert again.discount_amount == 0 and again.agency_markup_amount == 0 and again.net_amount == p.total_amount
