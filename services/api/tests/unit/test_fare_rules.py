"""Fare rules: suppliers' change and cancellation conditions reach shoppers in their own currency, for the whole
booking, and are shown as unknown rather than guessed when the supplier does not say."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from app.modules.pricing.engine import PriceBreakdown
from app.modules.search.offers import CachedOffer
from app.suppliers.base import FareTerms, SupplierOffer
from app.suppliers.mock import BRANDS, _whole_offer
from tests.unit.test_duffel import offer, ok, provider, search_criteria


def conditions(refund: dict[str, Any], change: dict[str, Any]) -> dict[str, Any]:
    return {"refund_before_departure": refund, "change_before_departure": change}


async def duffel_fare(conds: dict[str, Any] | None) -> FareTerms:
    raw = offer()
    if conds is None:
        raw.pop("conditions")
    else:
        raw["conditions"] = conds
    p, _ = provider(lambda r: ok({"id": "orq_1", "offers": [raw]}, 201))
    return (await p.search(search_criteria()))[0].fare


@pytest.mark.parametrize(("conds", "refund", "change", "known"), [
    (conditions({"allowed": True, "penalty_amount": "50.00", "penalty_currency": "GBP"},
                {"allowed": True, "penalty_amount": "0.00", "penalty_currency": "GBP"}), Decimal("50.00"), Decimal(0), True),
    (conditions({"allowed": False}, {"allowed": False}), None, None, True),
    (None, None, None, False),                                                         # supplier says nothing
    (conditions({"allowed": True, "penalty_amount": "40.00", "penalty_currency": "USD"},
                {"allowed": False}), Decimal("40.00"), None, False),                  # penalty in another currency
    (conditions({"allowed": True, "penalty_amount": None}, {"allowed": False}), Decimal(0), None, False),  # no amount
])
async def test_duffel_conditions(conds, refund, change, known):
    fare = await duffel_fare(conds)
    assert (fare.cancel_penalty, fare.change_penalty, fare.conditions_known) == (refund, change, known)
    assert fare.refundable is (refund is not None)


def test_mock_penalties_cover_every_passenger():
    flex = BRANDS["Flex"]["cancel_penalty"]
    assert _whole_offer(flex, {"adult": 2, "child": 1, "infant": 1}) == flex * 4
    assert _whole_offer(None, {"adult": 2}) is None


def cached(fare: FareTerms, rate: str = "1.25", currency: str = "USD") -> CachedOffer:
    supplier = SupplierOffer(provider_code="duffel", offer_ref="ref", journeys=[], currency="GBP",
                             total_amount=Decimal(100), taxes_amount=Decimal(0), passengers={"adult": 2},
                             fare=fare, validating_carrier="ZZ", expires_at=datetime(2030, 1, 1, tzinfo=UTC))
    price = PriceBreakdown(supplier_amount=Decimal(100), supplier_taxes=Decimal(0), supplier_currency="GBP",
                           fx_rate=Decimal(rate), fx_source="test", currency=currency, base_amount=Decimal(125),
                           markup_amount=Decimal(0), fees_amount=Decimal(0), total_amount=Decimal(125))
    return CachedOffer(id=uuid4(), provider_id=uuid4(), supplier=supplier, price=price, tenant_id=uuid4(),
                       channel="b2c", user_id=None)


FARE = FareTerms(brand="Flex", refundable=True, change_penalty=Decimal(0), cancel_penalty=Decimal("33.33"),
                 checked_bags=1, cabin_bags=1)


def test_rules_in_the_shoppers_currency():
    out = cached(FARE).to_public().fare
    assert (out.changes, out.change_fee) == ("free", None)
    assert (out.cancellation, out.cancellation_fee) == ("fee", Decimal("41.66"))   # 33.33 GBP x 1.25, to the cent


def test_not_allowed_and_unknown():
    out = cached(replace(FARE, refundable=False, change_penalty=None, cancel_penalty=None)).to_public().fare
    assert (out.changes, out.cancellation) == ("not_allowed", "not_allowed")
    assert out.change_fee is None and out.cancellation_fee is None
    out = cached(replace(FARE, conditions_known=False)).to_public().fare
    assert (out.changes, out.change_fee, out.cancellation, out.cancellation_fee) == ("unknown", None, "unknown", None)


def test_offers_cached_before_the_change_still_load():
    old = cached(FARE).to_json().replace(', "conditions_known": true', "")
    assert '"conditions_known"' not in old
    assert CachedOffer.from_json(old).supplier.fare.conditions_known is True
