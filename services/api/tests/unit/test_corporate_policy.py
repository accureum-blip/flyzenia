from datetime import date
from decimal import Decimal
from uuid import uuid4

from app.modules.corporate.policy import (
    ApprovalRule,
    Policy,
    TripFacts,
    allowed_cabin,
    evaluate,
    matching_rule,
    resolve_approver,
)

TODAY = date(2026, 12, 10)
POLICY = Policy(id=uuid4(), name="Standard", max_cabin="economy", long_haul_minutes=480,
                long_haul_max_cabin="premium_economy", max_fare_amount=Decimal("1500"), min_advance_days=7,
                refundable_only=False, blocked_carriers=("VK",))


def trip(**kw):
    base = dict(cabin="economy", longest_journey_minutes=300, departure_date=date(2027, 1, 20), carriers=("ZX",),
                refundable=False, fare_per_traveller=Decimal("400.00"), currency="GBP")
    return TripFacts(**{**base, **kw})


def codes(result):
    return [v.code for v in result.violations]


def test_no_policy_means_in_policy():
    assert evaluate(None, trip(cabin="first"), TODAY).in_policy


def test_within_policy():
    r = evaluate(POLICY, trip(), TODAY)
    assert r.in_policy and r.policy_name == "Standard"


def test_cabin_depends_on_journey_length():
    assert allowed_cabin(POLICY, 300) == "economy"
    assert allowed_cabin(POLICY, 480) == "premium_economy"
    assert codes(evaluate(POLICY, trip(cabin="premium_economy"), TODAY)) == ["cabin"]
    assert evaluate(POLICY, trip(cabin="premium_economy", longest_journey_minutes=600), TODAY).in_policy
    assert codes(evaluate(POLICY, trip(cabin="business", longest_journey_minutes=600), TODAY)) == ["cabin"]


def test_every_rule_reports_its_own_violation():
    r = evaluate(POLICY, trip(fare_per_traveller=Decimal("1500.01"), departure_date=date(2026, 12, 15),
                              carriers=("VK", "ZX")), TODAY)
    assert codes(r) == ["price", "advance", "carrier"]
    assert "VK" in r.violations[2].message
    strict = Policy(id=uuid4(), name="Strict", refundable_only=True)
    assert codes(evaluate(strict, trip(), TODAY)) == ["refundable"]
    assert evaluate(strict, trip(refundable=True), TODAY).in_policy


def rule(name, trigger, priority, *, dept=None, threshold=None, approver="any_approver", user=None):
    return ApprovalRule(id=uuid4(), name=name, department_id=dept, trigger=trigger,
                        amount_threshold=Decimal(threshold) if threshold else None, approver=approver,
                        approver_user_id=user, priority=priority)


def test_first_matching_rule_by_priority():
    eng = uuid4()
    rules = [rule("big", "amount_over", 10, threshold="2000"), rule("oop", "out_of_policy", 50),
             rule("eng-all", "always", 80, dept=eng)]
    pick = lambda **kw: (m.name if (m := matching_rule(rules, **kw)) else None)  # noqa: E731
    assert pick(department_id=None, in_policy=True, total=Decimal("100")) is None
    assert pick(department_id=None, in_policy=False, total=Decimal("100")) == "oop"
    assert pick(department_id=None, in_policy=False, total=Decimal("2500")) == "big"
    assert pick(department_id=eng, in_policy=True, total=Decimal("100")) == "eng-all"
    # Equal priority: the department-specific rule wins.
    tie = [rule("all", "always", 10), rule("dept", "always", 10, dept=eng)]
    assert matching_rule(tie, department_id=eng, in_policy=True, total=Decimal(1)).name == "dept"


def test_approver_resolution():
    manager, dept_approver, named = uuid4(), uuid4(), uuid4()
    lm = rule("lm", "always", 1, approver="line_manager")
    assert resolve_approver(lm, line_manager_user_id=manager, department_approver_user_id=dept_approver) == manager
    assert resolve_approver(lm, line_manager_user_id=None, department_approver_user_id=dept_approver) == dept_approver
    assert resolve_approver(rule("u", "always", 1, approver="user", user=named), line_manager_user_id=manager,
                            department_approver_user_id=None) == named
    assert resolve_approver(rule("a", "always", 1), line_manager_user_id=manager,
                            department_approver_user_id=dept_approver) is None
