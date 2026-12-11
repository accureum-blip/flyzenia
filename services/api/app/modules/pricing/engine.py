"""Pricing engine (blueprint §8.2 step 9, §9.4). Pure functions: no I/O.

For each rule kind the single most specific applicable rule wins:
partner > pricing profile > tenant > channel > global, then lowest priority
number, then most recent. Every component is rounded to the selling currency.

Order (blueprint §5):
  base          supplier amount converted to the selling currency
  discount      negotiated_discount, percent of base (+ fixed)        [partner sales only]
  markup        platform markup, percent of (base - discount)
  fees          platform service fees
  net           base - discount + markup + fees  (what a partner owes)
  agency markup the partner's own markup, percent of net (+ fixed)     [partner sales only]
  total         net + agency markup                (what the customer pays)
  commission    paid to the partner, percent of (base - discount)     [partner sales only]
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core.money import ZERO, round_money

ENGINE_VERSION = "pricing-v2"


@dataclass(frozen=True)
class PricingRule:
    id: UUID
    name: str
    kind: str                      # markup | service_fee | negotiated_discount | commission | agency_markup
    sales_channel: str | None
    tenant_id: UUID | None
    conditions: Mapping[str, Any]
    percent: Decimal
    fixed_amount: Decimal
    currency: str
    per_passenger: bool
    priority: int
    effective_from: datetime
    pricing_profile_id: UUID | None = None
    partner_id: UUID | None = None


PARTNER_ONLY_KINDS = ("negotiated_discount", "commission", "agency_markup")


@dataclass(frozen=True)
class PricingInput:
    supplier_amount: Decimal
    supplier_taxes: Decimal
    supplier_currency: str
    selling_currency: str
    passengers: int
    channel: str
    tenant_id: UUID
    origin: str
    destination: str
    provider_code: str
    cabin: str
    carrier: str = ""
    fare_brand: str = ""
    partner_id: UUID | None = None
    pricing_profile_id: UUID | None = None


@dataclass(frozen=True)
class PriceBreakdown:
    supplier_amount: Decimal
    supplier_taxes: Decimal
    supplier_currency: str
    fx_rate: Decimal
    fx_source: str
    currency: str
    base_amount: Decimal
    markup_amount: Decimal
    fees_amount: Decimal
    total_amount: Decimal
    commission_amount: Decimal = ZERO
    discount_amount: Decimal = ZERO
    agency_markup_amount: Decimal = ZERO
    applied_rules: list[dict[str, Any]] = field(default_factory=list)
    inputs: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {
            "supplier_amount": str(self.supplier_amount), "supplier_taxes": str(self.supplier_taxes),
            "supplier_currency": self.supplier_currency, "fx_rate": str(self.fx_rate), "fx_source": self.fx_source,
            "currency": self.currency, "base_amount": str(self.base_amount),
            "markup_amount": str(self.markup_amount), "fees_amount": str(self.fees_amount),
            "commission_amount": str(self.commission_amount), "total_amount": str(self.total_amount),
            "discount_amount": str(self.discount_amount), "agency_markup_amount": str(self.agency_markup_amount),
            "applied_rules": self.applied_rules, "inputs": self.inputs,
        }

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> "PriceBreakdown":
        dec = {k: Decimal(d[k]) for k in ("supplier_amount", "supplier_taxes", "fx_rate", "base_amount",
                                           "markup_amount", "fees_amount", "commission_amount", "total_amount")}
        dec |= {k: Decimal(d.get(k, "0")) for k in ("discount_amount", "agency_markup_amount")}
        return cls(supplier_currency=d["supplier_currency"], fx_source=d["fx_source"], currency=d["currency"],
                   applied_rules=list(d["applied_rules"]), inputs=dict(d["inputs"]), **dec)

    @property
    def net_amount(self) -> Decimal:
        """What a partner owes for the booking (the customer total less the partner's own markup)."""
        return self.total_amount - self.agency_markup_amount


FxTable = Mapping[tuple[str, str], tuple[Decimal, str]]


def fx_rate(fx: FxTable, base: str, quote: str) -> tuple[Decimal, str]:
    if base == quote:
        return Decimal(1), "identity"
    if (base, quote) not in fx:
        raise LookupError(f"no FX rate {base}->{quote}")
    return fx[(base, quote)]


def _matches(rule: PricingRule, inp: PricingInput) -> bool:
    if rule.sales_channel is not None and rule.sales_channel != inp.channel:
        return False
    if rule.tenant_id is not None and rule.tenant_id != inp.tenant_id:
        return False
    if rule.pricing_profile_id is not None and rule.pricing_profile_id != inp.pricing_profile_id:
        return False
    if rule.partner_id is not None and rule.partner_id != inp.partner_id:
        return False
    if rule.kind in PARTNER_ONLY_KINDS and inp.partner_id is None:
        return False
    facts = {"origin": inp.origin, "destination": inp.destination, "provider": inp.provider_code, "cabin": inp.cabin,
             "carrier": inp.carrier, "fare_brand": inp.fare_brand}
    return all(facts.get(k) == v for k, v in rule.conditions.items())


def select_rule(rules: list[PricingRule], kind: str, inp: PricingInput) -> PricingRule | None:
    candidates = [r for r in rules if r.kind == kind and _matches(r, inp)]
    if not candidates:
        return None
    return min(candidates, key=lambda r: (
        r.partner_id is None, r.pricing_profile_id is None, r.tenant_id is None, r.sales_channel is None,
        r.priority, -r.effective_from.timestamp()))


def _component(rule: PricingRule | None, base: Decimal, inp: PricingInput, fx: FxTable) -> tuple[Decimal, dict | None]:
    if rule is None:
        return ZERO, None
    rate, _ = fx_rate(fx, rule.currency, inp.selling_currency)
    multiplier = inp.passengers if rule.per_passenger else 1
    amount = base * rule.percent / Decimal(100) + rule.fixed_amount * rate * multiplier
    amount = round_money(amount, inp.selling_currency)
    return amount, {
        "id": str(rule.id), "name": rule.name, "kind": rule.kind, "percent": str(rule.percent),
        "fixed_amount": str(rule.fixed_amount), "currency": rule.currency, "per_passenger": rule.per_passenger,
        "amount": str(amount),
        **({"pricing_profile_id": str(rule.pricing_profile_id)} if rule.pricing_profile_id else {}),
        **({"partner_id": str(rule.partner_id)} if rule.partner_id else {}),
    }


def price(inp: PricingInput, rules: list[PricingRule], fx: FxTable) -> PriceBreakdown:
    rate, source = fx_rate(fx, inp.supplier_currency, inp.selling_currency)
    base = round_money(inp.supplier_amount * rate, inp.selling_currency)
    discount, discount_rule = _component(select_rule(rules, "negotiated_discount", inp), base, inp, fx)
    discount = min(max(discount, ZERO), base)
    fare = base - discount
    markup, markup_rule = _component(select_rule(rules, "markup", inp), fare, inp, fx)
    fees, fee_rule = _component(select_rule(rules, "service_fee", inp), fare, inp, fx)
    if fare + markup < 0:
        raise ValueError("negative selling fare")
    net = fare + markup + fees
    agency, agency_rule = _component(select_rule(rules, "agency_markup", inp), net, inp, fx)
    agency = max(agency, ZERO)
    commission, commission_rule = _component(select_rule(rules, "commission", inp), fare, inp, fx)
    commission = max(commission, ZERO)
    applied = [r for r in (discount_rule, markup_rule, fee_rule, agency_rule, commission_rule) if r]
    return PriceBreakdown(
        supplier_amount=inp.supplier_amount, supplier_taxes=inp.supplier_taxes,
        supplier_currency=inp.supplier_currency, fx_rate=rate, fx_source=source, currency=inp.selling_currency,
        base_amount=base, discount_amount=discount, markup_amount=markup, fees_amount=fees,
        agency_markup_amount=agency, commission_amount=commission, total_amount=net + agency,
        applied_rules=applied,
        inputs={"engine": ENGINE_VERSION, "channel": inp.channel, "tenant_id": str(inp.tenant_id),
                "passengers": inp.passengers, "origin": inp.origin, "destination": inp.destination,
                "provider": inp.provider_code, "cabin": inp.cabin, "carrier": inp.carrier,
                "fare_brand": inp.fare_brand,
                "partner_id": str(inp.partner_id) if inp.partner_id else None,
                "pricing_profile_id": str(inp.pricing_profile_id) if inp.pricing_profile_id else None},
    )
