"""Exchange-rate feed: ECB daily reference rates into public.fx_rates (Phase 1 gap: "needs a rate feed").

The ECB publishes EUR-based reference rates once per working day (around 16:00 CET). Every pair the platform
uses - pairs already in fx_rates plus every combination of currencies an active storefront sells in - is
refreshed from them, crosses derived through EUR. Rules:

* A new row is written only when the rate changes (history stays readable; pricing reads the latest row).
* A move larger than FX_FEED_MAX_CHANGE_PCT against the rate in force is held back and reported, so a bad
  feed cannot silently reprice everything; staff can then set it by hand in Settings.
* A manual rate stays in force until the next refresh changes that pair.
* Pairs the ECB does not quote are reported and left alone.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import permutations

import httpx
from defusedxml import ElementTree
from pydantic import BaseModel

from app.core import audit
from app.core.config import get_settings
from app.core.db import UnitOfWork
from app.core.errors import AppError
from app.core.jobs import TransientJobError, job
from app.core.logging import get_logger
from app.core.runtime import runtime

log = get_logger(__name__)
PLATFORM_TENANT = "00000000-0000-0000-0000-000000000001"
PLACES = Decimal("0.0000000001")
_ECB_NS = "{http://www.ecb.int/vocabulary/2002-08-01/eurofxref}"


class FeedUnavailable(AppError):
    status_code, code, title = 503, "fx_feed_unavailable", "Exchange-rate feed unavailable"


@dataclass
class EcbRates:
    as_of: date
    per_eur: dict[str, Decimal]  # 1 EUR = per_eur[c] c; includes EUR itself

    def cross(self, base: str, quote: str) -> Decimal | None:
        if base not in self.per_eur or quote not in self.per_eur:
            return None
        return (self.per_eur[quote] / self.per_eur[base]).quantize(PLACES)


class HeldBack(BaseModel):
    pair: str
    current: Decimal
    proposed: Decimal
    change_pct: float


class FxRefreshResult(BaseModel):
    source: str
    as_of: date
    updated: list[str]
    unchanged: int
    held_back: list[HeldBack]
    unsupported: list[str]


def parse_ecb(xml: bytes) -> EcbRates:
    try:
        root = ElementTree.fromstring(xml)
    except Exception as exc:  # defusedxml raises several types; all mean "not a usable feed"
        raise FeedUnavailable("The exchange-rate feed returned something unreadable") from exc
    day = root.find(f".//{_ECB_NS}Cube[@time]")
    if day is None:
        raise FeedUnavailable("The exchange-rate feed has no rates")
    rates = {"EUR": Decimal(1)}
    for cube in day.findall(f"{_ECB_NS}Cube"):
        cur, rate = cube.get("currency"), cube.get("rate")
        if cur and rate and Decimal(rate) > 0:
            rates[cur] = Decimal(rate)
    if len(rates) < 2:
        raise FeedUnavailable("The exchange-rate feed has no rates")
    return EcbRates(as_of=date.fromisoformat(day.get("time", "")), per_eur=rates)


async def fetch_ecb() -> EcbRates:
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as http:
            res = await http.get(get_settings().fx_feed_url)
            res.raise_for_status()
    except httpx.HTTPError as exc:
        raise FeedUnavailable(f"Could not reach the exchange-rate feed ({type(exc).__name__})") from exc
    return parse_ecb(res.content)


@dataclass
class _Plan:
    inserts: list[tuple[str, str, Decimal]] = field(default_factory=list)
    unchanged: int = 0
    held_back: list[HeldBack] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)


async def _pairs(uow: UnitOfWork) -> dict[tuple[str, str], Decimal | None]:
    """Every pair to keep current, with the rate in force (None if the pair has never had a rate)."""
    current = {(r.base.strip(), r.quote.strip()): r.rate for r in (await uow.execute(
        """select distinct on (base, quote) base, quote, rate from public.fx_rates
           where valid_from <= now() order by base, quote, valid_from desc""")).all()}
    sold = (await uow.execute(
        """select distinct unnest(s.currencies) from public.tenant_settings s
           join public.tenants t on t.id = s.tenant_id where t.status = 'active'""")).scalars().all()
    pairs: dict[tuple[str, str], Decimal | None] = dict.fromkeys(permutations(sorted(set(sold)), 2))
    pairs.update(current)
    return pairs


def plan(pairs: dict[tuple[str, str], Decimal | None], rates: EcbRates, max_change_pct: float) -> _Plan:
    out = _Plan()
    for (base, quote), now in sorted(pairs.items()):
        new = rates.cross(base, quote)
        if new is None:
            out.unsupported.append(f"{base}/{quote}")
        elif now is not None and new == now.quantize(PLACES):
            out.unchanged += 1
        elif now is not None and abs(new / now - 1) * 100 > max_change_pct:
            out.held_back.append(HeldBack(pair=f"{base}/{quote}", current=now, proposed=new,
                                          change_pct=round(float((new / now - 1) * 100), 2)))
        else:
            out.inserts.append((base, quote, new))
    return out


async def refresh(uow: UnitOfWork, rates: EcbRates | None = None) -> FxRefreshResult:
    """Pull the feed and write changed rates. Safe to repeat: an unchanged feed writes nothing."""
    s = get_settings()
    if s.fx_feed == "off":
        raise FeedUnavailable("The exchange-rate feed is switched off (FX_FEED=off); set rates by hand")
    rates = rates or await fetch_ecb()
    async with uow.system():
        p = plan(await _pairs(uow), rates, s.fx_feed_max_change_pct)
        for base, quote, rate in p.inserts:
            await uow.execute(
                "insert into public.fx_rates (base, quote, rate, source, valid_from) values (:b, :q, :r, :s, now())",
                {"b": base, "q": quote, "r": rate, "s": f"ecb:{rates.as_of.isoformat()}"})
    result = FxRefreshResult(source="ecb", as_of=rates.as_of, updated=[f"{b}/{q}" for b, q, _ in p.inserts],
                             unchanged=p.unchanged, held_back=p.held_back, unsupported=p.unsupported)
    if p.inserts or p.held_back:
        await audit.record(uow, action="fx_rate.feed_refreshed", resource_type="fx_rate", resource_id="ecb",
                           tenant_id=PLATFORM_TENANT,
                           after={"as_of": rates.as_of.isoformat(),
                                  **{f"{b}->{q}": str(r) for b, q, r in p.inserts}},
                           metadata={"held_back": [h.model_dump(mode="json") for h in p.held_back]})
    if p.held_back:
        log.warning("fx_feed_held_back", pairs=[h.pair for h in p.held_back])
    return result


@job("fx.refresh")
async def refresh_job() -> dict[str, object]:
    if get_settings().fx_feed == "off":
        return {"skipped": "FX_FEED=off"}
    try:
        async with runtime().db.unit_of_work(None) as uow:
            result = await refresh(uow)
    except FeedUnavailable as exc:
        raise TransientJobError(str(exc)) from exc
    return result.model_dump(mode="json")
