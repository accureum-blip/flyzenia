"""Corporate trips: policy check, booking, approvals, cost allocation (blueprint §8.3, §9.3).

    offer --policy--> in policy / violations --rules--> approval needed?
      no:  booking created, paid on account at once (credit, else wallet), fulfilled
      yes: booking held in pending_approval until the airline's offer expires
             approve -> paid on account -> fulfilled
             reject  -> approval_rejected
             expiry  -> expired
Nobody approves their own trip: the traveller and the booker are never the approver.
"""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from fastapi import Request

from app.core import audit
from app.core.config import get_settings
from app.core.crypto import decrypt_pii
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.core.jobs import job
from app.core.money import round_money
from app.core.runtime import runtime
from app.modules.agency.access import Agent
from app.modules.agency.bookings import _check_limits
from app.modules.agency.quotes import current_offer_id, match_key
from app.modules.bookings import queries
from app.modules.bookings.schemas import BookingOut, ContactIn, PassengerIn
from app.modules.bookings.service import (
    Attribution,
    check_passengers,
    check_price,
    insert_booking,
    lock_booking,
    pay_from_funds,
)
from app.modules.corporate import employees
from app.modules.corporate.access import can
from app.modules.corporate.policy import (
    ApprovalRule,
    Policy,
    PolicyResult,
    evaluate,
    facts_from_offer,
    matching_rule,
    resolve_approver,
)
from app.modules.corporate.schemas import (
    AllocationIn,
    ApprovalDecision,
    ApprovalSummary,
    CorporateBookingCreate,
    PolicyCheckOut,
    SpendLine,
    SpendReport,
    ViolationOut,
)
from app.modules.notifications.service import queue_email
from app.modules.sales.context import resolve_sales_context
from app.modules.search.offers import CachedOffer, load_offer
from app.modules.search.service import revalidate_offer


# --------------------------------------------------------------- loading --
async def _policy(uow: UnitOfWork, policy_id: UUID | None) -> Policy | None:
    if policy_id is None:
        return None
    async with uow.system():
        r = (await uow.execute("select * from public.corporate_travel_policies where id = :id",
                               {"id": policy_id})).first()
    if r is None:
        return None
    return Policy(id=r.id, name=r.name, max_cabin=r.max_cabin, long_haul_minutes=r.long_haul_minutes,
                  long_haul_max_cabin=r.long_haul_max_cabin, max_fare_amount=r.max_fare_amount,
                  min_advance_days=r.min_advance_days, refundable_only=r.refundable_only,
                  blocked_carriers=tuple(r.blocked_carriers))


async def _rules(uow: UnitOfWork, partner_id: UUID) -> list[ApprovalRule]:
    async with uow.system():
        rows = await uow.execute(
            """select id, name, department_id, trigger, amount_threshold, approver, approver_user_id, priority
               from public.corporate_approval_rules where partner_id = :p and status = 'active'""",
            {"p": partner_id})
        return [ApprovalRule(**r._mapping) for r in rows]


async def _employee_for(uow: UnitOfWork, agent: Agent, employee_id: UUID | None) -> Any:
    """The traveller: oneself (corporate.book_self or bookings.create) or anyone (bookings.create)."""
    mine = await employees.my_employee_row(uow, agent)
    if employee_id is None or (mine is not None and mine.id == employee_id):
        if mine is None:
            raise Unprocessable("You have no traveller profile in this company; ask your travel manager",
                                extra={"code": "no_employee_profile"})
        if not (await can(uow, agent, "corporate.book_self") or await can(uow, agent, "bookings.create")):
            raise Forbidden("Missing permission 'corporate.book_self'")
        emp = mine
    else:
        if not await can(uow, agent, "bookings.create"):
            raise Forbidden("You can only book your own trips", extra={"code": "book_self_only"})
        emp = await employees.employee_row(uow, agent.partner_id, employee_id)
    if emp.status != "active":
        raise Conflict("This employee is inactive", extra={"code": "employee_inactive"})
    return emp


def payment_method(agent: Agent) -> str:
    """Corporate trips are paid on account: credit, else wallet; card only if neither is enabled."""
    for m in ("credit", "wallet"):
        if m in agent.payment_methods:
            return m
    return "card"


async def _user_name(uow: UnitOfWork, user_id: UUID | None) -> str | None:
    if user_id is None:
        return None
    async with uow.system():
        return (await uow.execute("select coalesce(full_name, email::text) from public.user_profiles "
                                  "where id = :id", {"id": user_id})).scalar()


async def _assess(uow: UnitOfWork, agent: Agent, offer: CachedOffer, emp: Any
                  ) -> tuple[PolicyResult, ApprovalRule | None, UUID | None]:
    policy = await _policy(uow, emp.policy_id)
    result = evaluate(policy, facts_from_offer(offer), datetime.now(UTC).date())
    rule = matching_rule(await _rules(uow, agent.partner_id), department_id=emp.department_id,
                         in_policy=result.in_policy, total=offer.price.total_amount)
    approver = None
    if rule is not None:
        manager = emp.manager_user_id if emp.manager_membership == "active" else None
        approver = resolve_approver(rule, line_manager_user_id=manager,
                                    department_approver_user_id=emp.department_approver_user_id)
        if approver in (emp.user_id, agent.user_id):   # never approve one's own trip
            approver = None
    return result, rule, approver


# ------------------------------------------------------------ policy check --
async def policy_check(uow: UnitOfWork, request: Request, agent: Agent, offer_id: UUID,
                       employee_id: UUID | None) -> PolicyCheckOut:
    emp = await _employee_for(uow, agent, employee_id)
    ctx = await resolve_sales_context(uow, request)
    offer = await load_offer(runtime().redis, offer_id, ctx)
    result, rule, approver = await _assess(uow, agent, offer, emp)
    return PolicyCheckOut(
        employee_id=emp.id, employee_name=f"{emp.given_name} {emp.family_name}", policy_name=result.policy_name,
        in_policy=result.in_policy, violations=[ViolationOut(**v.to_json()) for v in result.violations],
        approval_required=rule is not None, approval_rule=rule.name if rule else None,
        approver_name=await _user_name(uow, approver), payment=payment_method(agent),
        currency=offer.price.currency, total_amount=offer.price.total_amount)


# ----------------------------------------------------------------- booking --
def _approval_deadline(offer: CachedOffer, offer_expires_at: datetime) -> datetime:
    """Approvals stay open for the configured window, closing 3 hours before departure (never before the offer)."""
    window = datetime.now(UTC) + timedelta(hours=get_settings().corporate_approval_hours)
    departure = offer.supplier.journeys[0].segments[0].departure_at - timedelta(hours=3)
    return max(min(window, departure), offer_expires_at)


async def _passenger(uow: UnitOfWork, emp: Any) -> PassengerIn:
    async with uow.system():
        t = (await uow.execute("select * from public.travellers where id = :id", {"id": emp.traveller_id})).one()
    return PassengerIn(passenger_type="adult", title=t.title, given_name=t.given_name, family_name=t.family_name,
                       date_of_birth=t.date_of_birth, gender=t.gender, nationality=t.nationality,
                       document_type=t.document_type, document_number=decrypt_pii(t.document_number_enc),
                       document_expiry=t.document_expiry, document_country=t.document_country)


async def _allocations(uow: UnitOfWork, agent: Agent, emp: Any, given: list[AllocationIn] | None,
                       total: Decimal, currency: str) -> list[tuple[UUID, str | None, Decimal, Decimal]]:
    """(cost_centre_id, project_code, percent, amount); amounts are rounded and the last one takes the remainder."""
    if given is None:
        if emp.cost_centre_id is None:
            raise Unprocessable("No cost centre: set one on the employee or department, or split the cost",
                                extra={"code": "no_cost_centre"})
        given = [AllocationIn(cost_centre_id=emp.cost_centre_id, percent=Decimal(100))]
    async with uow.system():
        ok = {r.id for r in await uow.execute(
            "select id from public.corporate_cost_centres where partner_id = :p and status = 'active'",
            {"p": agent.partner_id})}
    if any(a.cost_centre_id not in ok for a in given):
        raise Unprocessable("Unknown or closed cost centre", extra={"code": "unknown_cost_centre"})
    out: list[tuple[UUID, str | None, Decimal, Decimal]] = []
    remaining = total
    for i, a in enumerate(given):
        amount = remaining if i == len(given) - 1 else round_money(total * a.percent / 100, currency)
        remaining -= amount
        out.append((a.cost_centre_id, a.project_code, a.percent, amount))
    return out


async def create_trip(uow: UnitOfWork, request: Request, agent: Agent, body: CorporateBookingCreate) -> BookingOut:
    emp = await _employee_for(uow, agent, body.employee_id)
    ctx = await resolve_sales_context(uow, request)
    offer, _ = await revalidate_offer(uow, ctx, body.offer_id)
    check_price(offer, body.expected_total)
    passenger = await _passenger(uow, emp)
    check_passengers(offer, [passenger])
    await _check_limits(uow, agent, offer.price.total_amount, offer.price.currency)
    result, rule, approver = await _assess(uow, agent, offer, emp)
    reason = (body.reason or "").strip() or None
    if not result.in_policy and reason is None:
        raise Unprocessable("This trip is outside the travel policy: give a business reason",
                            extra={"code": "reason_required",
                                   "violations": [v.to_json() for v in result.violations]})
    split = await _allocations(uow, agent, emp, body.allocations, offer.price.total_amount, offer.price.currency)

    customer_id = await employees.company_customer(uow, agent)
    contact = body.contact or ContactIn(email=emp.email)
    status = "pending_approval" if rule is not None else "pending_payment"
    booking_id = await insert_booking(uow, ctx, offer, [passenger], contact, customer_id, Attribution(
        partner_id=agent.partner_id, parent_partner_id=agent.parent_partner_id,
        organisation_id=agent.organisation_id, branch_id=agent.branch_id, team_id=agent.team_id,
        corporate_employee_id=emp.id), status=status)

    async with uow.system():
        for cc, project, percent, amount in split:
            await uow.execute(
                """insert into public.corporate_cost_allocations
                     (booking_id, partner_id, cost_centre_id, project_code, percent, amount, currency)
                   values (:b, :p, :cc, :proj, :pct, :amt, :cur)""",
                {"b": booking_id, "p": agent.partner_id, "cc": cc, "proj": project, "pct": percent, "amt": amount,
                 "cur": offer.price.currency})
        b = (await uow.execute("select offer_expires_at, reference from public.bookings where id = :id",
                               {"id": booking_id})).one()
        approval_id = (await uow.execute(
            """insert into public.corporate_booking_approvals
                 (booking_id, partner_id, employee_id, policy_id, rule_id, in_policy, violations, traveller_reason,
                  status, approver_user_id, requested_by, expires_at, search_criteria, match_key)
               values (:b, :p, :e, :pol, :rule, :ok, cast(:v as jsonb), :why, :st, :appr, :by, :exp,
                       cast(:crit as jsonb), :mk) returning id""",
            {"b": booking_id, "p": agent.partner_id, "e": emp.id, "pol": result.policy_id,
             "rule": rule.id if rule else None, "ok": result.in_policy,
             "v": json.dumps([v.to_json() for v in result.violations]), "why": reason,
             "st": "pending" if rule else "not_required", "appr": approver, "by": agent.user_id,
             "exp": _approval_deadline(offer, b.offer_expires_at) if rule else b.offer_expires_at,
             "crit": json.dumps(offer.criteria) if offer.criteria else None,
             "mk": match_key(offer.supplier)})).scalar_one()

    await audit.record(uow, action="corporate.trip_requested", resource_type="booking", resource_id=booking_id,
                       tenant_id=agent.tenant_id, metadata={
                           "employee_id": str(emp.id), "in_policy": result.in_policy,
                           "violations": [v.code for v in result.violations],
                           "approval_rule": rule.name if rule else None,
                           "approver": str(approver) if approver else None})
    if rule is not None:
        await _notify_approvers(uow, agent, approval_id, approver, emp, b.reference, offer, reason, result,
                                _approval_deadline(offer, b.offer_expires_at))
        return await queries.get_booking(uow, booking_id)
    await _pay_on_account(uow, agent, booking_id)
    return await queries.get_booking(uow, booking_id)


async def _pay_on_account(uow: UnitOfWork, agent: Agent, booking_id: UUID) -> None:
    """Charge the company's account; if that is not possible the booking waits for a card payment.

    Returns nothing: an approver covering for a colleague may not be able to read the booking itself.
    """
    method = payment_method(agent)
    if method == "card":
        return
    b = await lock_booking(uow, booking_id)
    try:
        await pay_from_funds(uow, b, method)
    except Conflict as exc:   # funds checks run before anything is written
        await audit.record(uow, action="corporate.account_payment_failed", resource_type="booking",
                           resource_id=booking_id, tenant_id=agent.tenant_id,
                           metadata={"method": method, "reason": exc.detail,
                                     "code": (exc.extra or {}).get("code")})


# --------------------------------------------------------------- approvals --
APPROVAL_SQL = """
    select a.id, a.booking_id, b.reference as booking_reference, b.status::text as booking_status, a.status,
           t.given_name || ' ' || t.family_name as employee_name, d.name as department_name,
           coalesce((select string_agg(i.origin || '→' || i.destination, ', ' order by i.sequence)
                     from public.booking_items i where i.booking_id = b.id), '') as route,
           (select min(i.departure_at) from public.booking_items i where i.booking_id = b.id) as departure_at,
           b.currency, b.total_amount, a.in_policy, a.violations, a.traveller_reason,
           coalesce(rq.full_name, rq.email::text) as requested_by_name,
           coalesce(ap.full_name, ap.email::text) as approver_name,
           coalesce(dc.full_name, dc.email::text) as decided_by_name, a.decided_at, a.decision_note,
           a.expires_at, a.created_at, a.approver_user_id, a.requested_by, e.user_id as employee_user_id,
           a.partner_id, a.employee_id, a.search_criteria, a.match_key
    from public.corporate_booking_approvals a
    join public.bookings b on b.id = a.booking_id
    join public.corporate_employees e on e.id = a.employee_id
    join public.travellers t on t.id = e.traveller_id
    left join public.corporate_departments d on d.id = e.department_id
    left join public.user_profiles rq on rq.id = a.requested_by
    left join public.user_profiles ap on ap.id = a.approver_user_id
    left join public.user_profiles dc on dc.id = a.decided_by
"""


def _may_decide(r: Any, user_id: UUID, holds_approve: bool, acting_for: frozenset[UUID] = frozenset()) -> bool:
    """acting_for: approvers who have delegated their approvals to user_id right now."""
    if r.status != "pending" or user_id in (r.requested_by, r.employee_user_id):
        return False
    return r.approver_user_id == user_id or r.approver_user_id in acting_for or holds_approve


async def acting_for(uow: UnitOfWork, partner_id: UUID, user_id: UUID) -> frozenset[UUID]:
    """Approvers whose approvals user_id covers at the moment (active delegations)."""
    async with uow.system():
        return frozenset((await uow.execute(
            """select delegator_user_id from public.corporate_approval_delegations
               where partner_id = :p and delegate_user_id = :u and revoked_at is null
                 and starts_at <= now() and ends_at > now()""", {"p": partner_id, "u": user_id})).scalars().all())


async def delegates_of(uow: UnitOfWork, partner_id: UUID, approver: UUID) -> list[UUID]:
    async with uow.system():
        return list((await uow.execute(
            """select delegate_user_id from public.corporate_approval_delegations
               where partner_id = :p and delegator_user_id = :u and revoked_at is null
                 and starts_at <= now() and ends_at > now()""", {"p": partner_id, "u": approver})).scalars().all())


def _summary(r: Any, user_id: UUID, holds_approve: bool, covering: frozenset[UUID] = frozenset()) -> ApprovalSummary:
    data = {k: v for k, v in r._mapping.items() if k in ApprovalSummary.model_fields}
    return ApprovalSummary(**data, can_decide=_may_decide(r, user_id, holds_approve, covering))


async def list_approvals(uow: UnitOfWork, agent: Agent, *, status: str | None, mine: bool) -> list[ApprovalSummary]:
    """Requests the caller may decide (designated to them, or any if they hold corporate.approve), and their own.

    mine=true lists the caller's trips (travelling or booked by them), including those that needed no approval."""
    holds = await can(uow, agent, "corporate.approve")
    covering = await acting_for(uow, agent.partner_id, agent.user_id)
    async with uow.system():
        rows = await uow.execute(
            APPROVAL_SQL + """
            where a.partner_id = :p and (:mine or a.status <> 'not_required')
              and (cast(:status as text) is null or a.status = :status)
              and (case when :mine then (a.requested_by = :u or e.user_id = :u)
                        else (a.approver_user_id = :u or a.approver_user_id = any(:covering) or :holds
                              or a.requested_by = :u or e.user_id = :u) end)
            order by (a.status = 'pending') desc, a.created_at desc limit 200""",
            {"p": agent.partner_id, "status": status, "u": agent.user_id, "holds": holds, "mine": mine,
             "covering": list(covering)})
        return [_summary(r, agent.user_id, holds, covering) for r in rows]


async def _approval(uow: UnitOfWork, agent: Agent, approval_id: UUID, *, lock: bool = False) -> Any:
    async with uow.system():
        r = (await uow.execute(APPROVAL_SQL + " where a.id = :id and a.partner_id = :p"
                               + (" for update of a" if lock else ""),
                               {"id": approval_id, "p": agent.partner_id})).first()
    if r is None:
        raise NotFound("Approval request not found")
    return r


async def get_approval(uow: UnitOfWork, agent: Agent, approval_id: UUID) -> ApprovalSummary:
    r = await _approval(uow, agent, approval_id)
    holds = await can(uow, agent, "corporate.approve")
    covering = await acting_for(uow, agent.partner_id, agent.user_id)
    if not (holds or r.approver_user_id in covering
            or agent.user_id in (r.approver_user_id, r.requested_by, r.employee_user_id)):
        raise NotFound("Approval request not found")
    return _summary(r, agent.user_id, holds, covering)


async def decide(uow: UnitOfWork, request: Request, agent: Agent, approval_id: UUID,
                 body: ApprovalDecision) -> ApprovalSummary:
    r = await _approval(uow, agent, approval_id, lock=True)
    holds = await can(uow, agent, "corporate.approve")
    if r.status != "pending":
        raise Conflict(f"This request is already {r.status}", extra={"code": "approval_closed"})
    if agent.user_id in (r.requested_by, r.employee_user_id):
        raise Forbidden("You cannot approve your own trip", extra={"code": "self_approval"})
    if not _may_decide(r, agent.user_id, holds, await acting_for(uow, agent.partner_id, agent.user_id)):
        raise Forbidden("This request is for another approver", extra={"code": "not_approver"})
    b = await lock_booking(uow, r.booking_id)
    if b.status != "pending_approval":
        raise Conflict(f"The booking is {b.status}", extra={"code": "approval_closed"})
    now = datetime.now(UTC)
    if r.expires_at <= now:   # the expiry sweeper closes it; nothing is written here
        raise Conflict("This approval request has expired; the trip must be searched and requested again",
                       extra={"code": "approval_expired"})

    approve = body.decision == "approve"
    if approve and b.offer_expires_at <= now:
        # The airline's offer lapsed while waiting: find the same flights again and move the trip to them.
        booking_id = await _reprice(uow, request, agent, r, b)
        r = await _approval(uow, agent, approval_id, lock=True)
    else:
        booking_id = r.booking_id
    async with uow.system():
        await uow.execute(
            """update public.corporate_booking_approvals set status = :s, decided_by = :u, decided_at = now(),
                 decision_note = :n where id = :id""",
            {"s": "approved" if approve else "rejected", "u": agent.user_id, "n": body.note, "id": approval_id})
        await uow.set_status_reason(f"{'approved' if approve else 'rejected'} by "
                                    f"{await _user_name(uow, agent.user_id)}")
        await uow.execute("update public.bookings set status = cast(:s as public.booking_status) where id = :id",
                          {"s": "pending_payment" if approve else "approval_rejected", "id": booking_id})
    await audit.record(uow, action=f"corporate.trip_{'approved' if approve else 'rejected'}",
                       resource_type="booking", resource_id=booking_id, tenant_id=agent.tenant_id,
                       metadata={"approval_id": str(approval_id), "note": body.note})
    await _notify_decision(uow, agent, r, approve, body.note)
    if approve:
        await _pay_on_account(uow, agent, booking_id)
    return await get_approval(uow, agent, approval_id)


async def _reprice(uow: UnitOfWork, request: Request, agent: Agent, r: Any, old: Any) -> UUID:
    """Same flights and fare from a fresh search, at no more than the requested price and no worse on policy.

    The old booking is cancelled ("re-priced as ...") and the approval moves to the new booking, which keeps
    the traveller, contact, attribution and cost split. Returns the new booking id (still pending_approval).
    """
    if not r.search_criteria or not r.match_key:
        raise Conflict("The airline's offer has expired; the trip must be searched and requested again",
                       extra={"code": "approval_expired"})
    ctx = await resolve_sales_context(uow, request)
    lookup = SimpleNamespace(offer={"id": str(uuid4())}, search_criteria=r.search_criteria, match_key=r.match_key)
    try:
        offer_id = await current_offer_id(uow, ctx, lookup)
    except Conflict as exc:
        raise Conflict("These flights or this fare are no longer available; the trip must be requested again",
                       extra={"code": "approval_unavailable"}) from exc
    offer, _ = await revalidate_offer(uow, ctx, offer_id)
    if offer.price.currency != old.currency.strip() or offer.price.total_amount > old.total_amount:
        raise Conflict(f"The price has gone up from {old.total_amount} to {offer.price.total_amount} "
                       f"{offer.price.currency}; the trip must be requested again",
                       extra={"code": "approval_price_increased", "new_total": str(offer.price.total_amount)})
    async with uow.system():
        emp = await employees.employee_row(uow, r.partner_id, r.employee_id)
        attribution = (await uow.execute(
            """select partner_id, parent_partner_id, organisation_id, branch_id, team_id, corporate_employee_id,
                      contact_email::text as contact_email, contact_phone, customer_id
               from public.bookings where id = :id""", {"id": old.id})).one()
        split = (await uow.execute(
            """select cost_centre_id, project_code, percent from public.corporate_cost_allocations
               where booking_id = :b order by percent desc, cost_centre_id""", {"b": old.id})).all()
    requester = SimpleNamespace(partner_id=r.partner_id, user_id=r.requested_by)
    result, _, _ = await _assess(uow, requester, offer, emp)  # type: ignore[arg-type]
    before = {v["code"] for v in (r.violations or [])}
    if any(v.code not in before for v in result.violations):
        raise Conflict("At the new price the trip breaks more of the travel policy; it must be requested again",
                       extra={"code": "approval_policy_changed"})
    passenger = await _passenger(uow, emp)
    new_id = await insert_booking(
        uow, ctx, offer, [passenger], ContactIn(email=attribution.contact_email, phone=attribution.contact_phone),
        attribution.customer_id, Attribution(
            partner_id=attribution.partner_id, parent_partner_id=attribution.parent_partner_id,
            organisation_id=attribution.organisation_id, branch_id=attribution.branch_id,
            team_id=attribution.team_id, corporate_employee_id=attribution.corporate_employee_id),
        status="pending_approval")
    total, remaining = offer.price.total_amount, offer.price.total_amount
    async with uow.system():
        for i, a in enumerate(split):
            amount = remaining if i == len(split) - 1 else round_money(total * a.percent / 100, offer.price.currency)
            remaining -= amount
            await uow.execute(
                """insert into public.corporate_cost_allocations
                     (booking_id, partner_id, cost_centre_id, project_code, percent, amount, currency)
                   values (:b, :p, :cc, :proj, :pct, :amt, :cur)""",
                {"b": new_id, "p": r.partner_id, "cc": a.cost_centre_id, "proj": a.project_code, "pct": a.percent,
                 "amt": amount, "cur": offer.price.currency})
        # The trip stays the requester's (agents only see bookings they made).
        await uow.execute(
            """update public.bookings set booked_by_user_id = (select booked_by_user_id from public.bookings
                                                               where id = :old) where id = :new""",
            {"old": old.id, "new": new_id})
        new_ref = (await uow.execute("select reference from public.bookings where id = :id",
                                     {"id": new_id})).scalar_one()
        await uow.set_status_reason(f"offer expired during approval; re-priced as {new_ref}")
        await uow.execute(
            """update public.bookings set status = 'cancelled', cancelled_at = now(), cancellation_reason = :why
               where id = :id""", {"why": f"re-priced as {new_ref} on approval", "id": old.id})
        await uow.execute(
            """update public.corporate_booking_approvals set booking_id = :new, in_policy = :ok,
                      violations = cast(:v as jsonb), previous_booking_ids = previous_booking_ids || :old
               where id = :id""",
            {"new": new_id, "ok": result.in_policy, "v": json.dumps([v.to_json() for v in result.violations]),
             "old": [old.id], "id": r.id})
    await audit.record(uow, action="corporate.trip_repriced", resource_type="booking", resource_id=new_id,
                       tenant_id=agent.tenant_id,
                       metadata={"approval_id": str(r.id), "previous_booking": old.reference,
                                 "previous_total": str(old.total_amount), "new_total": str(total)})
    return new_id


async def withdraw(uow: UnitOfWork, agent: Agent, approval_id: UUID) -> ApprovalSummary:
    """The requester or traveller takes the request back; the held booking is cancelled."""
    r = await _approval(uow, agent, approval_id, lock=True)
    if agent.user_id not in (r.requested_by, r.employee_user_id):
        raise Forbidden("Only the requester or the traveller can withdraw this request")
    if r.status != "pending":
        raise Conflict(f"This request is already {r.status}", extra={"code": "approval_closed"})
    await lock_booking(uow, r.booking_id)
    async with uow.system():
        await uow.execute("update public.corporate_booking_approvals set status = 'cancelled' where id = :id",
                          {"id": approval_id})
        await uow.set_status_reason("approval request withdrawn")
        await uow.execute("update public.bookings set status = 'cancelled', cancelled_at = now(), "
                          "cancellation_reason = 'approval request withdrawn' where id = :id", {"id": r.booking_id})
    await audit.record(uow, action="corporate.trip_withdrawn", resource_type="booking", resource_id=r.booking_id,
                       tenant_id=agent.tenant_id, metadata={"approval_id": str(approval_id)})
    return await get_approval(uow, agent, approval_id)


async def _expire(uow: UnitOfWork, booking_ids: list[UUID]) -> None:
    async with uow.system():
        await uow.set_status_reason("approval not given in time")
        await uow.execute("update public.bookings set status = 'expired' where id = any(:ids) "
                          "and status = 'pending_approval'", {"ids": booking_ids})
        await uow.execute("update public.corporate_booking_approvals set status = 'expired' "
                          "where booking_id = any(:ids) and status = 'pending'", {"ids": booking_ids})


@job("corporate.expire_approvals")
async def expire_approvals() -> int:
    async with runtime().db.unit_of_work(None) as uow:
        ids = list((await uow.execute(
            """select b.id from public.bookings b join public.corporate_booking_approvals a on a.booking_id = b.id
               where b.status = 'pending_approval' and a.expires_at < now()
               for update of b skip locked""")).scalars().all())
        if ids:
            await _expire(uow, ids)
    return len(ids)


async def on_cancelled(uow: UnitOfWork, booking_id: UUID) -> None:
    """A held corporate booking was cancelled through the general cancel endpoint."""
    async with uow.system():
        await uow.execute("update public.corporate_booking_approvals set status = 'cancelled' "
                          "where booking_id = :b and status = 'pending'", {"b": booking_id})


# ----------------------------------------------------------- notifications --
async def _approver_emails(uow: UnitOfWork, partner_id: UUID, approver: UUID | None, exclude: set[UUID]) -> list[str]:
    """The designated approver and whoever covers for them now; or everyone who holds corporate.approve."""
    async with uow.system():
        if approver is not None:
            rows = await uow.execute("select id, email::text as email from public.user_profiles where id = any(:u)",
                                     {"u": [approver, *await delegates_of(uow, partner_id, approver)]})
        else:
            rows = await uow.execute(
                """select distinct u.id, u.email::text as email from public.b2b_partner_users m
                   join public.user_profiles u on u.id = m.user_id
                   join public.user_role_assignments a on a.user_id = m.user_id and a.revoked_at is null
                   join public.role_permissions rp on rp.role_id = a.role_id
                                                  and rp.permission_code = 'corporate.approve'
                   where m.partner_id = :p and m.status = 'active'
                     and app.scope_partner(a.scope_type, a.scope_id) = :p""", {"p": partner_id})
        return [r.email for r in rows if r.id not in exclude]


async def _notify_approvers(uow: UnitOfWork, agent: Agent, approval_id: UUID, approver: UUID | None, emp: Any,
                            reference: str, offer: CachedOffer, reason: str | None, result: PolicyResult,
                            deadline: datetime) -> None:
    exclude = {agent.user_id} | ({emp.user_id} if emp.user_id else set())
    route = ", ".join(f"{j.origin}→{j.destination} {j.departure_at:%d %b %Y}" for j in offer.supplier.journeys)
    issues = "\n".join(f"  - {v.message}" for v in result.violations) or "  (within policy)"
    for email in await _approver_emails(uow, agent.partner_id, approver, exclude):
        await queue_email(uow, tenant_id=agent.tenant_id, template="approval_requested", recipient=email, payload={
            "traveller": f"{emp.given_name} {emp.family_name}", "reference": reference, "route": route,
            "total": str(offer.price.total_amount), "currency": offer.price.currency, "issues": issues,
            "reason": reason or "—", "expires": f"{deadline:%d %b %Y %H:%M} UTC",
        }, dedupe_key=f"approval:{approval_id}:requested:{email}")


@job("corporate.approval_reminders")
async def approval_reminders() -> int:
    """Remind approvers (and their cover) once about requests waiting longer than the reminder delay."""
    hours = get_settings().corporate_approval_reminder_hours
    sent = 0
    async with runtime().db.unit_of_work(None) as uow:
        async with uow.system():
            rows = (await uow.execute(
                APPROVAL_SQL + """ where a.status = 'pending' and a.reminded_at is null and a.expires_at > now()
                                     and a.created_at < now() - make_interval(hours => :h)
                                   for update of a skip locked""", {"h": hours})).all()
            for r in rows:
                tenant = (await uow.execute("select tenant_id from public.b2b_partners where id = :p",
                                            {"p": r.partner_id})).scalar_one()
                exclude = {r.requested_by} | ({r.employee_user_id} if r.employee_user_id else set())
                for email in await _approver_emails(uow, r.partner_id, r.approver_user_id, exclude):
                    await queue_email(uow, tenant_id=tenant, template="approval_reminder", recipient=email, payload={
                        "traveller": r.employee_name, "reference": r.booking_reference, "route": r.route,
                        "total": str(r.total_amount), "currency": r.currency.strip(),
                        "expires": f"{r.expires_at:%d %b %Y %H:%M} UTC"},
                        dedupe_key=f"approval:{r.id}:reminder:{email}")
                    sent += 1
                await uow.execute("update public.corporate_booking_approvals set reminded_at = now() where id = :id",
                                  {"id": r.id})
    return sent


async def _notify_decision(uow: UnitOfWork, agent: Agent, r: Any, approve: bool, note: str | None) -> None:
    async with uow.system():
        emails = {e for (e,) in await uow.execute(
            """select u.email::text from public.user_profiles u where u.id = :rq
               union select e.email from public.corporate_employees e where e.id = :emp""",
            {"rq": r.requested_by, "emp": r.employee_id})}
    for email in emails:
        await queue_email(uow, tenant_id=agent.tenant_id, template="approval_decided", recipient=email, payload={
            "reference": r.booking_reference, "traveller": r.employee_name, "route": r.route,
            "decision": "approved" if approve else "not approved", "note": note or "—",
            "next": "It is being booked and paid on the company account." if approve
                    else "The booking has been released.",
        }, dedupe_key=f"approval:{r.id}:decided:{email}")


# ------------------------------------------------------------------ spend --
async def spend(uow: UnitOfWork, agent: Agent, date_from: date, date_to: date) -> SpendReport:
    """Spend by cost centre and project, by booking date: trips that were booked (confirmed, ticketed, or
    cancelled after confirmation), net of what came back on cancellation (split like the cost)."""
    if not (await can(uow, agent, "corporate.policies_manage") or await can(uow, agent, "reports.read")
            or await can(uow, agent, "invoices.read")):
        raise Forbidden("Missing permission 'reports.read'")
    async with uow.system():
        rows = (await uow.execute(
            """select cc.id as cost_centre_id, cc.code as cost_centre_code, cc.name as cost_centre_name,
                      a.project_code, count(distinct a.booking_id) filter (where b.status <> 'cancelled') as trips,
                      count(distinct a.booking_id) filter (where b.status = 'cancelled') as cancelled_trips,
                      a.currency, sum(a.amount) as gross,
                      sum(case when b.status = 'cancelled'
                               then round(coalesce(b.customer_refund_amount, 0) * a.percent / 100, 2) else 0 end)
                        as refunded
               from public.corporate_cost_allocations a
               join public.bookings b on b.id = a.booking_id
               join public.corporate_cost_centres cc on cc.id = a.cost_centre_id
               where a.partner_id = :p
                 and (b.status in ('confirmed', 'ticketed', 'cancel_requested')
                      or (b.status = 'cancelled' and b.confirmed_at is not null))
                 and b.created_at >= cast(:f as date) and b.created_at < cast(:t as date) + 1
               group by cc.id, cc.code, cc.name, a.project_code, a.currency
               order by cc.code, a.project_code nulls first""",
            {"p": agent.partner_id, "f": date_from, "t": date_to})).all()
    lines = [SpendLine(**r._mapping, amount=r.gross - r.refunded) for r in rows]
    return SpendReport(date_from=date_from, date_to=date_to, currency=agent.currency, lines=lines,
                       total=sum((ln.amount for ln in lines), Decimal(0)))
