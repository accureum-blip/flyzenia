"""Pricing engine (blueprint §8.2 step 9, §9.4). Pure functions: no I/O.

For each rule kind (markup, service fee) the single most specific applicable
rule wins: tenant-specific > channel-specific > global, then lowest priority
number, then most recent. Every component is rounded to the selling currency,
and total = base + markup + fees exactly.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core.money import ZERO, round_money

ENGINE_VERSION = "pricing-v1"


@dataclass(frozen=True)
class PricingRule:
    id: UUID
    name: str
    kind: str                      # markup | service_fee
    sales_channel: str | None
    tenant_id: UUID | None
    conditions: Mapping[str, Any]
    percent: Decimal
    fixed_amount: Decimal
    currency: str
    per_passenger: bool
    priority: int
    effective_from: datetime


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
    applied_rules: list[dict[str, Any]] = field(default_factory=list)
    inputs: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {
            "supplier_amount": str(self.supplier_amount), "supplier_taxes": str(self.supplier_taxes),
            "supplier_currency": self.supplier_currency, "fx_rate": str(self.fx_rate), "fx_source": self.fx_source,
            "currency": self.currency, "base_amount": str(self.base_amount),
            "markup_amount": str(self.markup_amount), "fees_amount": str(self.fees_amount),
            "commission_amount": str(self.commission_amount), "total_amount": str(self.total_amount),
            "applied_rules": self.applied_rules, "inputs": self.inputs,
        }

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> "PriceBreakdown":
        dec = {k: Decimal(d[k]) for k in ("supplier_amount", "supplier_taxes", "fx_rate", "base_amount",
                                           "markup_amount", "fees_amount", "commission_amount", "total_amount")}
        return cls(supplier_currency=d["supplier_currency"], fx_source=d["fx_source"], currency=d["currency"],
                   applied_rules=list(d["applied_rules"]), inputs=dict(d["inputs"]), **dec)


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
    facts = {"origin": inp.origin, "destination": inp.destination, "provider": inp.provider_code, "cabin": inp.cabin}
    return all(facts.get(k) == v for k, v in rule.conditions.items())


def select_rule(rules: list[PricingRule], kind: str, inp: PricingInput) -> PricingRule | None:
    candidates = [r for r in rules if r.kind == kind and _matches(r, inp)]
    if not candidates:
        return None
    return min(candidates, key=lambda r: (
        r.tenant_id is None, r.sales_channel is None, r.priority, -r.effective_from.timestamp()))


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
    }


def price(inp: PricingInput, rules: list[PricingRule], fx: FxTable) -> PriceBreakdown:
    rate, source = fx_rate(fx, inp.supplier_currency, inp.selling_currency)
    base = round_money(inp.supplier_amount * rate, inp.selling_currency)
    markup, markup_rule = _component(select_rule(rules, "markup", inp), base, inp, fx)
    fees, fee_rule = _component(select_rule(rules, "service_fee", inp), base, inp, fx)
    if base + markup < 0:
        raise ValueError("negative selling fare")
    return PriceBreakdown(
        supplier_amount=inp.supplier_amount, supplier_taxes=inp.supplier_taxes,
        supplier_currency=inp.supplier_currency, fx_rate=rate, fx_source=source, currency=inp.selling_currency,
        base_amount=base, markup_amount=markup, fees_amount=fees, total_amount=base + markup + fees,
        applied_rules=[r for r in (markup_rule, fee_rule) if r],
        inputs={"engine": ENGINE_VERSION, "channel": inp.channel, "tenant_id": str(inp.tenant_id),
                "passengers": inp.passengers, "origin": inp.origin, "destination": inp.destination,
                "provider": inp.provider_code, "cabin": inp.cabin},
    )
