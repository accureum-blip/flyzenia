"""Travel policy and approval rules (blueprint §8.3). Pure functions: no I/O.

A policy check yields `in_policy` or a list of violations. The approval rule is
the first active rule, by priority, whose department and trigger match; no rule
means no approval is needed.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

CABIN_RANK = {"economy": 0, "premium_economy": 1, "business": 2, "first": 3}
CABIN_LABEL = {"economy": "Economy", "premium_economy": "Premium economy", "business": "Business", "first": "First"}


@dataclass(frozen=True)
class Policy:
    id: UUID
    name: str
    max_cabin: str = "economy"
    long_haul_minutes: int | None = None
    long_haul_max_cabin: str | None = None
    max_fare_amount: Decimal | None = None
    min_advance_days: int | None = None
    refundable_only: bool = False
    blocked_carriers: tuple[str, ...] = ()


@dataclass(frozen=True)
class TripFacts:
    """What the policy looks at, from an offer (per traveller amounts, in the company's currency)."""

    cabin: str
    longest_journey_minutes: int
    departure_date: date
    carriers: tuple[str, ...]
    refundable: bool
    fare_per_traveller: Decimal
    currency: str


@dataclass(frozen=True)
class Violation:
    code: str        # cabin | price | advance | refundable | carrier
    message: str

    def to_json(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


@dataclass(frozen=True)
class PolicyResult:
    policy_id: UUID | None
    policy_name: str | None
    violations: list[Violation] = field(default_factory=list)

    @property
    def in_policy(self) -> bool:
        return not self.violations


def allowed_cabin(policy: Policy, longest_journey_minutes: int) -> str:
    if (policy.long_haul_minutes is not None and policy.long_haul_max_cabin is not None
            and longest_journey_minutes >= policy.long_haul_minutes):
        return max(policy.max_cabin, policy.long_haul_max_cabin, key=CABIN_RANK.__getitem__)
    return policy.max_cabin


def evaluate(policy: Policy | None, trip: TripFacts, today: date) -> PolicyResult:
    if policy is None:
        return PolicyResult(None, None)
    out: list[Violation] = []
    cabin = allowed_cabin(policy, trip.longest_journey_minutes)
    if CABIN_RANK[trip.cabin] > CABIN_RANK[cabin]:
        out.append(Violation("cabin", f"{CABIN_LABEL[trip.cabin]} is above the {CABIN_LABEL[cabin].lower()} "
                                      "allowed for this trip"))
    if policy.max_fare_amount is not None and trip.fare_per_traveller > policy.max_fare_amount:
        out.append(Violation("price", f"Fare {trip.fare_per_traveller} {trip.currency} is over the "
                                      f"{policy.max_fare_amount:.2f} {trip.currency} limit"))
    if policy.min_advance_days is not None:
        days = (trip.departure_date - today).days
        if days < policy.min_advance_days:
            out.append(Violation("advance", f"Booked {days} days ahead; the policy asks for "
                                            f"{policy.min_advance_days}"))
    if policy.refundable_only and not trip.refundable:
        out.append(Violation("refundable", "Only refundable fares are allowed"))
    blocked = sorted(set(trip.carriers) & set(policy.blocked_carriers))
    if blocked:
        out.append(Violation("carrier", f"Airline {', '.join(blocked)} is not allowed"))
    return PolicyResult(policy.id, policy.name, out)


@dataclass(frozen=True)
class ApprovalRule:
    id: UUID
    name: str
    department_id: UUID | None
    trigger: str               # always | out_of_policy | amount_over
    amount_threshold: Decimal | None
    approver: str              # line_manager | department_approver | user | any_approver
    approver_user_id: UUID | None
    priority: int


def matching_rule(rules: list[ApprovalRule], *, department_id: UUID | None, in_policy: bool,
                  total: Decimal) -> ApprovalRule | None:
    def fires(r: ApprovalRule) -> bool:
        if r.department_id is not None and r.department_id != department_id:
            return False
        if r.trigger == "always":
            return True
        if r.trigger == "out_of_policy":
            return not in_policy
        return r.amount_threshold is not None and total > r.amount_threshold

    candidates = [r for r in rules if fires(r)]
    return min(candidates, key=lambda r: (r.priority, r.department_id is None)) if candidates else None


def resolve_approver(rule: ApprovalRule, *, line_manager_user_id: UUID | None,
                     department_approver_user_id: UUID | None) -> UUID | None:
    """The designated approver; None means anyone holding corporate.approve may decide."""
    if rule.approver == "user":
        return rule.approver_user_id
    if rule.approver == "line_manager":
        return line_manager_user_id or department_approver_user_id
    if rule.approver == "department_approver":
        return department_approver_user_id
    return None


def facts_from_offer(offer: Any) -> TripFacts:
    """TripFacts from a CachedOffer (supplier offer + price breakdown)."""
    s = offer.supplier
    travellers = sum(s.passengers.values()) or 1
    segments = [seg for j in s.journeys for seg in j.segments]
    top_cabin = max((seg.cabin for seg in segments), key=CABIN_RANK.__getitem__, default="economy")
    return TripFacts(
        cabin=top_cabin,
        longest_journey_minutes=max(j.duration_minutes for j in s.journeys),
        departure_date=s.journeys[0].departure_at.date(),
        carriers=tuple(sorted({seg.carrier for seg in segments})),
        refundable=s.fare.refundable,
        fare_per_traveller=(offer.price.total_amount / travellers).quantize(Decimal("0.01")),
        currency=offer.price.currency,
    )
