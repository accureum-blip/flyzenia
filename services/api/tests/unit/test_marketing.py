from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from app.modules.marketing import links
from app.modules.marketing.attribution import landing_path
from app.modules.marketing.channels import campaign_running, generate_feed_token, hash_token, scope_decision
from app.modules.marketing.feed import TOKEN_RE
from app.modules.provider_routing.performance import RoutingSettings, rank_providers, score_provider
from app.modules.search.service import dedupe, itinerary_key
from app.suppliers.base import FareTerms, Journey, Segment, SupplierOffer

TENANT = UUID("00000000-0000-0000-0000-0000000000b1")


# ------------------------------------------------------------------ links --
def test_link_round_trip_and_tamper() -> None:
    token = links.sign({"u": "link", "c": "chan", "t": str(TENANT), "o": None})
    payload = links.verify(token, "link")
    assert payload == {"u": "link", "c": "chan", "t": str(TENANT)}   # None values are dropped
    body, mac = token.split(".")
    forged = links.sign({"u": "link", "c": "other", "t": str(TENANT)}).split(".")[0]
    assert links.verify(f"{forged}.{mac}", "link") is None
    assert links.verify(token, "click") is None          # a link is not an attribution cookie
    assert links.verify("garbage", "link") is None
    assert links.verify(f"{body}.", "link") is None


def test_link_expiry() -> None:
    token = links.sign({"u": "click", "a": "x", "e": 1000})
    assert links.verify(token, "click", now=999) is not None
    assert links.verify(token, "click", now=1000) is None


def test_ip_hash_is_stable_and_not_raw() -> None:
    assert links.hash_ip("203.0.113.5") == links.hash_ip("203.0.113.5")
    assert "203.0.113.5" not in (links.hash_ip("203.0.113.5") or "")
    assert links.hash_ip(None) is None


def test_feed_token_format() -> None:
    token, prefix, digest = generate_feed_token()
    m = TOKEN_RE.match(token)
    assert m and m.group(1) == prefix and digest == hash_token(token)


# ----------------------------------------------------------------- scopes --
def test_scope_brand_must_be_switched_on() -> None:
    assert scope_decision([], TENANT, ()) == "brand_not_enabled"
    assert scope_decision([("tenant", str(TENANT), False)], TENANT, ()) == "brand_not_enabled"
    assert scope_decision([("tenant", str(uuid4()), True)], TENANT, ()) == "brand_not_enabled"
    assert scope_decision([("tenant", str(TENANT), True)], TENANT, ("LHR", "JFK")) is None


def test_scope_airport_off_excludes_route() -> None:
    scopes = [("tenant", str(TENANT), True), ("airport", "JFK", False), ("airport", "LHR", True)]
    assert scope_decision(scopes, TENANT, ("LHR", "JFK")) == "route_excluded"
    assert scope_decision(scopes, TENANT, ("LHR", "CDG")) is None


def test_campaign_running() -> None:
    @dataclass
    class C:
        is_active: bool
        starts_on: date | None
        ends_on: date | None

    today = date(2026, 12, 11)
    assert campaign_running(C(True, None, None), today)
    assert not campaign_running(C(False, None, None), today)
    assert not campaign_running(C(True, date(2026, 12, 12), None), today)
    assert not campaign_running(C(True, None, date(2026, 12, 10)), today)
    assert campaign_running(C(True, today, today), today)


def test_landing_path() -> None:
    q = {"origin": "LHR", "destination": "JFK", "departure_date": "2027-01-10", "adults": 2, "return_date": None}
    assert landing_path({"o": "abc", "q": q}, True) == "/book/abc"
    assert landing_path({"o": "abc", "q": q}, False) == (
        "/flights?origin=LHR&destination=JFK&departure_date=2027-01-10&adults=2")
    assert landing_path({"p": "/trips"}, False) == "/trips"
    assert landing_path({"p": "//evil.example"}, False) == "/"
    assert landing_path({}, False) == "/"


# ---------------------------------------------------------------- scoring --
def test_score_provider() -> None:
    s = RoutingSettings(min_calls=10, latency_target_ms=1000)
    pid = uuid4()
    assert score_provider(pid, {"calls": 5, "ok": 5}, s).status == "unknown"
    good = score_provider(pid, {"calls": 100, "ok": 99, "search_calls": 90, "search_ok": 90, "book_calls": 10,
                                "book_ok": 9, "p95_latency_ms": 500}, s)
    assert good.status == "healthy" and good.score == Decimal("99.20") and good.book_success == Decimal("0.9")
    slow = score_provider(pid, {"calls": 100, "ok": 100, "p95_latency_ms": 4000}, s)
    assert slow.status == "healthy" and slow.score == Decimal("85.00")
    assert score_provider(pid, {"calls": 100, "ok": 80, "p95_latency_ms": 100}, s).status == "degraded"
    assert score_provider(pid, {"calls": 100, "ok": 40, "p95_latency_ms": 100}, s).status == "paused"


@dataclass(frozen=True)
class P:
    id: UUID
    priority: int
    code: str


def test_rank_providers() -> None:
    a, b, c = P(uuid4(), 10, "a"), P(uuid4(), 20, "b"), P(uuid4(), 30, "c")
    scores = {a.id: ("paused", Decimal(30)), b.id: ("healthy", Decimal(90)), c.id: ("healthy", Decimal(95))}
    assert rank_providers([a, b, c], scores, "priority") == [a, b, c]
    assert rank_providers([a, b, c], scores, "performance") == [c, b]
    # unknown providers rank after healthy ones but before degraded; paused only if nothing else is left
    scores[b.id] = ("degraded", Decimal(80))
    assert rank_providers([a, b, c], {**scores, c.id: ("unknown", None)}, "performance") == [c, b]
    all_paused = {a.id: ("paused", Decimal(10)), b.id: ("paused", Decimal(40))}
    assert rank_providers([a, b], all_paused, "performance") == [b]


# ----------------------------------------------------------------- dedupe --
def _offer(flight: str, provider: str = "mock") -> SupplierOffer:
    dep = datetime(2027, 1, 10, 9, tzinfo=UTC)
    seg = Segment(carrier="FZ", carrier_name="Fly", flight_number=flight, origin="LHR", destination="JFK",
                  departure_at=dep, arrival_at=dep + timedelta(hours=8), cabin="economy")
    return SupplierOffer(
        provider_code=provider, offer_ref=f"{provider}-{flight}",
        journeys=[Journey(origin="LHR", destination="JFK", departure_at=dep, arrival_at=seg.arrival_at,
                          duration_minutes=480, segments=[seg])],
        fare=FareTerms(brand="Light", refundable=False, change_penalty=None, cancel_penalty=None, checked_bags=0,
                       cabin_bags=1),
        passengers={"adult": 1}, validating_carrier="FZ", currency="GBP", total_amount=Decimal(120),
        taxes_amount=Decimal(20), expires_at=dep)


def test_dedupe_keeps_cheapest_then_best_ranked() -> None:
    x1, x2, y = _offer("1", "p1"), _offer("1", "p2"), _offer("2", "p2")
    assert itinerary_key(x1) == itinerary_key(x2) != itinerary_key(y)
    assert dedupe([(0, x1, Decimal(120), "x1"), (1, x2, Decimal(110), "x2"), (1, y, Decimal(90), "y")]) == ["x2", "y"]
    assert dedupe([(1, x1, Decimal(120), "x1"), (0, x2, Decimal(120), "x2")]) == ["x2"]



def test_brand_choice_in_scope_decision():
    on = [("tenant", str(TENANT), True)]
    off = [("tenant", str(TENANT), False)]
    assert scope_decision(on, TENANT, (), brand_choice=False) == "brand_opted_out"
    assert scope_decision(on, TENANT, (), brand_choice=None) is None
    assert scope_decision(off, TENANT, (), brand_choice=True, self_serve=True) == "brand_not_enabled"
    assert scope_decision([], TENANT, (), brand_choice=True, self_serve=False) == "brand_not_enabled"
    assert scope_decision([], TENANT, (), brand_choice=True, self_serve=True) is None
    assert scope_decision([], TENANT, (), brand_choice=None, self_serve=True) == "brand_not_enabled"
