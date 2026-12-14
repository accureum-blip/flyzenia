"""Promo codes and offers for the platform's own website (docs/AGENCY_CRM.md, "Promotions").

Only customers of the platform's website get them: the sale must be on the platform tenant's B2C channel, with no
partner, agency or API client behind it. Agents (partner desks, agency CRMs and white-label agency websites) never
see or use them.

A promotion with a code applies when the customer enters it; one without a code is an offer that applies by itself
when the trip matches (the best one if several do). A code replaces any automatic offer; they never stack.

The discount comes off the trip price (fare, taxes and fees; not extra seats or bags). On a cruise paid by deposit
it comes off the balance. Uses are counted from bookings that were not abandoned (expired or not confirmed).
"""

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.money import ZERO, round_money
from app.modules.pricing.engine import fx_rate
from app.modules.pricing.service import load_fx
from app.modules.promotions.schemas import (
    PromotionIn,
    PromotionOut,
    PromotionUpdate,
    PublicOffer,
    RedemptionOut,
)
from app.modules.sales.context import SalesContext

# Bookings in these states no longer hold their use of a promotion.
ABANDONED = ("expired", "supplier_failed")


@dataclass(frozen=True)
class Trip:
    product: str              # flight | hotel | car | cruise
    total: Decimal            # trip price in the selling currency (no extras)
    currency: str
    origin: str | None
    destination: str | None
    start: date | None
    deposit: Decimal | None = None


@dataclass(frozen=True)
class Applied:
    promotion_id: UUID
    code: str | None
    name: str
    description: str | None
    amount: Decimal
    currency: str


def eligible(ctx: SalesContext) -> bool:
    """The platform's own website, sold to a customer: never agents, agencies or API clients."""
    return (ctx.channel == "b2c" and ctx.tenant_kind == "platform" and ctx.partner_id is None
            and ctx.api_client_id is None)


def flight_trip(offer: Any) -> Trip:
    first = offer.supplier.journeys[0]
    return Trip("flight", offer.price.total_amount, offer.price.currency, first.origin, first.destination,
                first.departure_at.date())


def product_trip(offer: Any) -> Trip:
    s = offer.supplier
    dep = offer.deposit()
    # Hotels, cars and cruises are matched on their place: the hotel's city, the pick-up (or drop-off) place, the
    # cruise port.
    return Trip(s.product, offer.price.total_amount, offer.price.currency, s.location, s.end_location or s.location,
                s.start_at.date() if s.start_at else None, dep[0] if dep else None)


def _fail(message: str, code: str) -> Unprocessable:
    return Unprocessable(message, extra={"code": code})


# ------------------------------------------------------------------ pricing --
async def _discount(uow: UnitOfWork, p: Any, trip: Trip) -> tuple[Decimal, str | None]:
    """(discount, reason it does not apply). Amounts in the promotion's currency are converted at today's rate."""
    rate = Decimal(1)
    if p.currency and p.currency.strip() != trip.currency:
        try:
            rate, _ = fx_rate(await load_fx(uow, {p.currency.strip()}, trip.currency), p.currency.strip(),
                              trip.currency)
        except LookupError:
            return ZERO, "promo_currency"
    if p.min_spend is not None and trip.total < p.min_spend * rate:
        return ZERO, "promo_min_spend"
    if p.kind == "percent":
        amount = trip.total * p.value / Decimal(100)
    else:
        amount = p.value * rate
    if p.max_discount is not None:
        amount = min(amount, p.max_discount * rate)
    # On a deposit booking it comes off the balance, and some balance stays to pay.
    ceiling = trip.total - trip.deposit - Decimal(1) if trip.deposit else trip.total
    amount = min(round_money(amount, trip.currency), ceiling)
    return (amount, None) if amount > ZERO else (ZERO, "promo_not_applicable")


def _matches(p: Any, trip: Trip) -> str | None:
    if trip.product not in p.products:
        return "promo_not_applicable"
    if p.origins and (trip.origin or "").upper() not in p.origins:
        return "promo_not_applicable"
    if p.destinations and (trip.destination or "").upper() not in p.destinations:
        return "promo_not_applicable"
    if trip.start and ((p.travel_from and trip.start < p.travel_from) or (p.travel_to and trip.start > p.travel_to)):
        return "promo_travel_dates"
    return None


async def _uses(uow: UnitOfWork, promotion_id: UUID, *, user_id: UUID | None = None,
                email: str | None = None) -> int:
    customer = ""
    if user_id or email:
        customer = " and (r.user_id = :u or lower(r.email) = lower(:e))"
    return int((await uow.execute(
        f"""select count(*) from public.promotion_redemptions r join public.bookings b on b.id = r.booking_id
            where r.promotion_id = :p and b.status::text <> all(:gone){customer}""",
        {"p": promotion_id, "gone": list(ABANDONED), "u": user_id, "e": email or ""})).scalar_one())


async def _has_booked(uow: UnitOfWork, user_id: UUID | None, email: str | None) -> bool:
    return (await uow.execute(
        """select 1 from public.bookings b
           left join public.customers c on c.id = b.customer_id
           where b.confirmed_at is not null
             and (b.booked_by_user_id = :u or c.user_id = :u or lower(b.contact_email::text) = lower(:e))
           limit 1""", {"u": user_id, "e": email or ""})).first() is not None


_LIVE = """p.tenant_id = :t and p.status = 'active' and p.starts_at <= now()
           and (p.ends_at is null or p.ends_at > now())"""


async def _check(uow: UnitOfWork, p: Any, trip: Trip, user_id: UUID | None, email: str | None
                 ) -> tuple[Decimal, str | None]:
    if reason := _matches(p, trip):
        return ZERO, reason
    if p.max_redemptions is not None and await _uses(uow, p.id) >= p.max_redemptions:
        return ZERO, "promo_used_up"
    if p.per_customer_limit is not None and (user_id or email) and \
            await _uses(uow, p.id, user_id=user_id, email=email) >= p.per_customer_limit:
        return ZERO, "promo_already_used"
    if p.first_booking_only and await _has_booked(uow, user_id, email):
        return ZERO, "promo_first_booking"
    return await _discount(uow, p, trip)


REASONS = {
    "promo_not_found": "This promo code is not valid",
    "promo_expired": "This promo code has expired or is not active yet",
    "promo_not_applicable": "This promo code does not apply to this trip",
    "promo_travel_dates": "This promo code is for other travel dates",
    "promo_min_spend": "This trip does not reach the minimum spend for this promo code",
    "promo_used_up": "This promo code has been fully used",
    "promo_already_used": "You have already used this promo code",
    "promo_first_booking": "This promo code is for your first booking",
    "promo_currency": "This promo code cannot be used in this currency",
    "promo_not_eligible": "Promo codes are for customers booking on our website",
}


async def apply(uow: UnitOfWork, ctx: SalesContext, trip: Trip, code: str | None, *, user_id: UUID | None,
                email: str | None) -> Applied | None:
    """The promotion for this sale: the code given (refused with a reason if it does not apply), else the best
    automatic offer, else none."""
    code = (code or "").strip().upper() or None
    if not eligible(ctx):
        if code:
            raise _fail(REASONS["promo_not_eligible"], "promo_not_eligible")
        return None
    async with uow.system():
        if code:
            p = (await uow.execute("select * from public.promotions p where p.tenant_id = :t and p.code = :c",
                                   {"t": ctx.tenant_id, "c": code})).first()
            if p is None:
                raise _fail(REASONS["promo_not_found"], "promo_not_found")
            live = (await uow.execute(f"select 1 from public.promotions p where p.id = :id and {_LIVE}",
                                      {"id": p.id, "t": ctx.tenant_id})).first()
            if live is None:
                raise _fail(REASONS["promo_expired"], "promo_expired")
            amount, reason = await _check(uow, p, trip, user_id, email)
            if reason:
                raise _fail(REASONS[reason], reason)
            return Applied(p.id, p.code, p.name, p.description, amount, trip.currency)
        best: Applied | None = None
        for p in (await uow.execute(f"select * from public.promotions p where p.code is null and {_LIVE}",
                                    {"t": ctx.tenant_id})).all():
            amount, reason = await _check(uow, p, trip, user_id, email)
            if not reason and (best is None or amount > best.amount):
                best = Applied(p.id, None, p.name, p.description, amount, trip.currency)
        return best


async def record(uow: UnitOfWork, applied: Applied, booking_id: UUID, tenant_id: UUID, user_id: UUID | None,
                 email: str) -> None:
    """The booking's use of the promotion. Call inside uow.system()."""
    await uow.execute(
        """insert into public.promotion_redemptions (promotion_id, booking_id, tenant_id, user_id, email, amount,
                                                     currency)
           values (:p, :b, :t, :u, :e, :a, :c)""",
        {"p": applied.promotion_id, "b": booking_id, "t": tenant_id, "u": user_id, "e": email.strip().lower(),
         "a": applied.amount, "c": applied.currency})


# ------------------------------------------------------------------- admin --
_LIST_SQL = """
    select p.*,
           case when p.status = 'paused' then 'paused'
                when p.ends_at is not null and p.ends_at <= now() then 'ended'
                when p.starts_at > now() then 'scheduled'
                when p.max_redemptions is not null and coalesce(u.uses, 0) >= p.max_redemptions then 'used_up'
                else 'live' end as state,
           coalesce(u.uses, 0)::int as uses, coalesce(g.given, '{}'::jsonb) as given
    from public.promotions p
    left join lateral (
      select jsonb_object_agg(x.currency, x.total) as given
      from (select r.currency, sum(r.amount) as total
            from public.promotion_redemptions r join public.bookings b on b.id = r.booking_id
            where r.promotion_id = p.id and b.status::text <> all(:gone) group by r.currency) x
    ) g on true
    left join lateral (
      select count(*) as uses from public.promotion_redemptions r join public.bookings b on b.id = r.booking_id
      where r.promotion_id = p.id and b.status::text <> all(:gone)
    ) u on true
"""


def _out(r: Any) -> PromotionOut:
    given = r.given if isinstance(r.given, dict) else json.loads(r.given or "{}")
    return PromotionOut(
        **{k: v for k, v in r._mapping.items() if k in PromotionOut.model_fields and k not in ("state", "uses")},
        state=r.state, uses=r.uses,
        discount_given={c.strip(): round_money(Decimal(str(v)), c.strip()) for c, v in given.items()})


async def platform_tenant(uow: UnitOfWork) -> UUID:
    async with uow.system():
        tid = (await uow.execute("select id from public.tenants where kind = 'platform' limit 1")).scalar()
    if tid is None:
        raise NotFound("No platform tenant")
    return tid


async def list_promotions(uow: UnitOfWork) -> list[PromotionOut]:
    tenant = await platform_tenant(uow)
    async with uow.system():
        rows = (await uow.execute(
            _LIST_SQL + " where p.tenant_id = :t order by p.status, p.created_at desc",
            {"t": tenant, "gone": list(ABANDONED)})).all()
    return [_out(r) for r in rows]


async def get(uow: UnitOfWork, promotion_id: UUID) -> PromotionOut:
    async with uow.system():
        r = (await uow.execute(_LIST_SQL + " where p.id = :id", {"id": promotion_id, "gone": list(ABANDONED)})).first()
    if r is None:
        raise NotFound("Promotion not found")
    return _out(r)


async def create(uow: UnitOfWork, body: PromotionIn) -> PromotionOut:
    assert uow.principal is not None
    tenant = await platform_tenant(uow)
    values = body.model_dump(exclude={"starts_at"} if body.starts_at is None else set())  # else: now
    async with uow.system():
        if body.code and (await uow.execute("select 1 from public.promotions where code = :c",
                                            {"c": body.code})).first():
            raise Conflict("A promotion with that code exists", extra={"code": "promo_exists"})
        cols = ", ".join(values)
        pid = (await uow.execute(
            f"insert into public.promotions (tenant_id, created_by, {cols}) "
            f"values (:tenant, :by, {', '.join(':' + k for k in values)}) returning id",
            {**values, "tenant": tenant, "by": uow.principal.user_id})).scalar_one()
    await audit.record(uow, action="promotion.created", resource_type="promotion", resource_id=pid,
                       tenant_id=tenant, after=body.model_dump(mode="json"))
    return await get(uow, pid)


async def update(uow: UnitOfWork, promotion_id: UUID, body: PromotionUpdate) -> PromotionOut:
    before = await get(uow, promotion_id)
    changes = body.model_dump(exclude_unset=True)
    for key in ("name", "status", "featured"):
        if key in changes and changes[key] is None:
            changes.pop(key)
    if not changes:
        return before
    if changes.get("ends_at") and changes["ends_at"] <= before.starts_at:
        raise Unprocessable("The end must be after the start")
    async with uow.system():
        sets = ", ".join(f"{k} = :{k}" for k in changes)
        await uow.execute(f"update public.promotions set {sets} where id = :id", {**changes, "id": promotion_id})
    await audit.record(uow, action="promotion.updated", resource_type="promotion", resource_id=promotion_id,
                       before={"status": before.status, "name": before.name},
                       after={k: str(v) if v is not None else None for k, v in changes.items()})
    return await get(uow, promotion_id)


async def redemptions(uow: UnitOfWork, promotion_id: UUID) -> list[RedemptionOut]:
    async with uow.system():
        rows = (await uow.execute(
            """select r.booking_id, b.reference, b.status::text as status, r.email, r.currency, r.amount,
                      b.total_amount, r.created_at
               from public.promotion_redemptions r join public.bookings b on b.id = r.booking_id
               where r.promotion_id = :p order by r.created_at desc limit 500""", {"p": promotion_id})).all()
    return [RedemptionOut(**{**r._mapping, "currency": r.currency.strip()}) for r in rows]


# ------------------------------------------------------------------ public --
async def featured(uow: UnitOfWork, ctx: SalesContext) -> list[PublicOffer]:
    if not eligible(ctx):
        return []
    async with uow.system():
        rows = (await uow.execute(
            f"""select * from public.promotions p where p.featured and {_LIVE}
                order by p.created_at desc limit 12""", {"t": ctx.tenant_id})).all()
    return [PublicOffer(**{k: v for k, v in r._mapping.items() if k in PublicOffer.model_fields}) for r in rows]
