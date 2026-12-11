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
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import Request

from app.core import audit
from app.core.crypto import decrypt_pii
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.core.jobs import job
from app.core.money import round_money
from app.core.runtime import runtime
from app.modules.agency.access import Agent
from app.modules.agency.bookings import _check_limits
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
                  status, approver_user_id, requested_by, expires_at)
               values (:b, :p, :e, :pol, :rule, :ok, cast(:v as jsonb), :why, :st, :appr, :by, :exp) returning id""",
            {"b": booking_id, "p": agent.partner_id, "e": emp.id, "pol": result.policy_id,
             "rule": rule.id if rule else None, "ok": result.in_policy,
             "v": json.dumps([v.to_json() for v in result.violations]), "why": reason,
             "st": "pending" if rule else "not_required", "appr": approver, "by": agent.user_id,
             "exp": b.offer_expires_at})).scalar_one()

    await audit.record(uow, action="corporate.trip_requested", resource_type="booking", resource_id=booking_id,
                       tenant_id=agent.tenant_id, metadata={
                           "employee_id": str(emp.id), "in_policy": result.in_policy,
                           "violations": [v.code for v in result.violations],
                           "approval_rule": rule.name if rule else None,
                           "approver": str(approver) if approver else None})
    if rule is not None:
        await _notify_approvers(uow, agent, approval_id, approver, emp, b.reference, offer, reason, result)
        return await queries.get_booking(uow, booking_id)
    return await _pay_on_account(uow, agent, booking_id)


async def _pay_on_account(uow: UnitOfWork, agent: Agent, booking_id: UUID) -> BookingOut:
    """Charge the company's account; if that is not possible the booking waits for a card payment."""
    method = payment_method(agent)
    if method == "card":
        return await queries.get_booking(uow, booking_id)
    b = await lock_booking(uow, booking_id)
    try:
        await pay_from_funds(uow, b, method)
        return await queries.get_booking(uow, booking_id)
    except Conflict as exc:   # funds checks run before anything is written
        await audit.record(uow, action="corporate.account_payment_failed", resource_type="booking",
                           resource_id=booking_id, tenant_id=agent.tenant_id,
                           metadata={"method": method, "reason": exc.detail,
                                     "code": (exc.extra or {}).get("code")})
        return await queries.get_booking(uow, booking_id)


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
           a.partner_id, a.employee_id
    from public.corporate_booking_approvals a
    join public.bookings b on b.id = a.booking_id
    join public.corporate_employees e on e.id = a.employee_id
    join public.travellers t on t.id = e.traveller_id
    left join public.corporate_departments d on d.id = e.department_id
    left join public.user_profiles rq on rq.id = a.requested_by
    left join public.user_profiles ap on ap.id = a.approver_user_id
    left join public.user_profiles dc on dc.id = a.decided_by
"""


def _may_decide(r: Any, user_id: UUID, holds_approve: bool) -> bool:
    if r.status != "pending" or user_id in (r.requested_by, r.employee_user_id):
        return False
    return r.approver_user_id == user_id or holds_approve


def _summary(r: Any, user_id: UUID, holds_approve: bool) -> ApprovalSummary:
    data = {k: v for k, v in r._mapping.items() if k in ApprovalSummary.model_fields}
    return ApprovalSummary(**data, can_decide=_may_decide(r, user_id, holds_approve))


async def list_approvals(uow: UnitOfWork, agent: Agent, *, status: str | None, mine: bool) -> list[ApprovalSummary]:
    """Requests the caller may decide (designated to them, or any if they hold corporate.approve), and their own.

    mine=true lists the caller's trips (travelling or booked by them), including those that needed no approval."""
    holds = await can(uow, agent, "corporate.approve")
    async with uow.system():
        rows = await uow.execute(
            APPROVAL_SQL + """
            where a.partner_id = :p and (:mine or a.status <> 'not_required')
              and (cast(:status as text) is null or a.status = :status)
              and (case when :mine then (a.requested_by = :u or e.user_id = :u)
                        else (a.approver_user_id = :u or :holds or a.requested_by = :u or e.user_id = :u) end)
            order by (a.status = 'pending') desc, a.created_at desc limit 200""",
            {"p": agent.partner_id, "status": status, "u": agent.user_id, "holds": holds, "mine": mine})
        return [_summary(r, agent.user_id, holds) for r in rows]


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
    if not (holds or agent.user_id in (r.approver_user_id, r.requested_by, r.employee_user_id)):
        raise NotFound("Approval request not found")
    return _summary(r, agent.user_id, holds)


async def decide(uow: UnitOfWork, agent: Agent, approval_id: UUID, body: ApprovalDecision) -> ApprovalSummary:
    r = await _approval(uow, agent, approval_id, lock=True)
    holds = await can(uow, agent, "corporate.approve")
    if r.status != "pending":
        raise Conflict(f"This request is already {r.status}", extra={"code": "approval_closed"})
    if agent.user_id in (r.requested_by, r.employee_user_id):
        raise Forbidden("You cannot approve your own trip", extra={"code": "self_approval"})
    if not _may_decide(r, agent.user_id, holds):
        raise Forbidden("This request is for another approver", extra={"code": "not_approver"})
    b = await lock_booking(uow, r.booking_id)
    if b.status != "pending_approval":
        raise Conflict(f"The booking is {b.status}", extra={"code": "approval_closed"})
    now = datetime.now(UTC)
    if b.offer_expires_at <= now:   # the expiry sweeper closes it; nothing is written here
        raise Conflict("The airline's offer has expired; the trip must be searched and requested again",
                       extra={"code": "approval_expired"})

    approve = body.decision == "approve"
    async with uow.system():
        await uow.execute(
            """update public.corporate_booking_approvals set status = :s, decided_by = :u, decided_at = now(),
                 decision_note = :n where id = :id""",
            {"s": "approved" if approve else "rejected", "u": agent.user_id, "n": body.note, "id": approval_id})
        await uow.set_status_reason(f"{'approved' if approve else 'rejected'} by "
                                    f"{await _user_name(uow, agent.user_id)}")
        await uow.execute("update public.bookings set status = cast(:s as public.booking_status) where id = :id",
                          {"s": "pending_payment" if approve else "approval_rejected", "id": r.booking_id})
    await audit.record(uow, action=f"corporate.trip_{'approved' if approve else 'rejected'}",
                       resource_type="booking", resource_id=r.booking_id, tenant_id=agent.tenant_id,
                       metadata={"approval_id": str(approval_id), "note": body.note})
    await _notify_decision(uow, agent, r, approve, body.note)
    if approve:
        await _pay_on_account(uow, agent, r.booking_id)
    return await get_approval(uow, agent, approval_id)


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
        await uow.set_status_reason("approval not given before the airline's offer expired")
        await uow.execute("update public.bookings set status = 'expired' where id = any(:ids) "
                          "and status = 'pending_approval'", {"ids": booking_ids})
        await uow.execute("update public.corporate_booking_approvals set status = 'expired' "
                          "where booking_id = any(:ids) and status = 'pending'", {"ids": booking_ids})


@job("corporate.expire_approvals")
async def expire_approvals() -> int:
    async with runtime().db.unit_of_work(None) as uow:
        ids = list((await uow.execute(
            "select id from public.bookings where status = 'pending_approval' and offer_expires_at < now() "
            "for update skip locked")).scalars().all())
        if ids:
            await _expire(uow, ids)
    return len(ids)


async def on_cancelled(uow: UnitOfWork, booking_id: UUID) -> None:
    """A held corporate booking was cancelled through the general cancel endpoint."""
    async with uow.system():
        await uow.execute("update public.corporate_booking_approvals set status = 'cancelled' "
                          "where booking_id = :b and status = 'pending'", {"b": booking_id})


# ----------------------------------------------------------- notifications --
async def _approver_emails(uow: UnitOfWork, agent: Agent, approver: UUID | None, exclude: set[UUID]) -> list[str]:
    async with uow.system():
        if approver is not None:
            rows = await uow.execute("select id, email::text as email from public.user_profiles where id = :u",
                                     {"u": approver})
        else:
            rows = await uow.execute(
                """select distinct u.id, u.email::text as email from public.b2b_partner_users m
                   join public.user_profiles u on u.id = m.user_id
                   join public.user_role_assignments a on a.user_id = m.user_id and a.revoked_at is null
                   join public.role_permissions rp on rp.role_id = a.role_id
                                                  and rp.permission_code = 'corporate.approve'
                   where m.partner_id = :p and m.status = 'active'
                     and app.scope_partner(a.scope_type, a.scope_id) = :p""", {"p": agent.partner_id})
        return [r.email for r in rows if r.id not in exclude]


async def _notify_approvers(uow: UnitOfWork, agent: Agent, approval_id: UUID, approver: UUID | None, emp: Any,
                            reference: str, offer: CachedOffer, reason: str | None, result: PolicyResult) -> None:
    exclude = {agent.user_id} | ({emp.user_id} if emp.user_id else set())
    route = ", ".join(f"{j.origin}→{j.destination} {j.departure_at:%d %b %Y}" for j in offer.supplier.journeys)
    issues = "\n".join(f"  - {v.message}" for v in result.violations) or "  (within policy)"
    for email in await _approver_emails(uow, agent, approver, exclude):
        await queue_email(uow, tenant_id=agent.tenant_id, template="approval_requested", recipient=email, payload={
            "traveller": f"{emp.given_name} {emp.family_name}", "reference": reference, "route": route,
            "total": str(offer.price.total_amount), "currency": offer.price.currency, "issues": issues,
            "reason": reason or "—", "expires": f"{offer.supplier.expires_at:%d %b %Y %H:%M} UTC",
        }, dedupe_key=f"approval:{approval_id}:requested:{email}")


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
    """Booked spend (confirmed and ticketed trips) by cost centre and project, by booking date."""
    if not (await can(uow, agent, "corporate.policies_manage") or await can(uow, agent, "reports.read")
            or await can(uow, agent, "invoices.read")):
        raise Forbidden("Missing permission 'reports.read'")
    async with uow.system():
        rows = (await uow.execute(
            """select cc.id as cost_centre_id, cc.code as cost_centre_code, cc.name as cost_centre_name,
                      a.project_code, count(distinct a.booking_id) as trips, a.currency, sum(a.amount) as amount
               from public.corporate_cost_allocations a
               join public.bookings b on b.id = a.booking_id
               join public.corporate_cost_centres cc on cc.id = a.cost_centre_id
               where a.partner_id = :p and b.status in ('confirmed', 'ticketed', 'cancel_requested')
                 and b.created_at >= cast(:f as date) and b.created_at < cast(:t as date) + 1
               group by cc.id, cc.code, cc.name, a.project_code, a.currency
               order by cc.code, a.project_code nulls first""",
            {"p": agent.partner_id, "f": date_from, "t": date_to})).all()
    lines = [SpendLine(**r._mapping) for r in rows]
    return SpendReport(date_from=date_from, date_to=date_to, currency=agent.currency, lines=lines,
                       total=sum((ln.amount for ln in lines), Decimal(0)))
