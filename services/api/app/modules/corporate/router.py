"""Corporate travel API (blueprint §4.3, §8.3): set-up, employees, policy check, trips, approvals, spend."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse

from app.core.auth import CurrentPrincipal
from app.core.csvout import Format, csv_response
from app.core.db import Uow
from app.core.errors import NotFound, Unprocessable
from app.core.idempotency import run_idempotent
from app.modules.bookings.schemas import BookingOut
from app.modules.corporate import employees, setup, trips
from app.modules.corporate.access import can, require_corporate, require_manage
from app.modules.corporate.schemas import (
    ApprovalDecision,
    ApprovalRuleIn,
    ApprovalRuleUpdate,
    ApprovalSummary,
    CorporateBookingCreate,
    CostCentreIn,
    CostCentreUpdate,
    DepartmentIn,
    DepartmentUpdate,
    EmployeeIn,
    EmployeeOut,
    EmployeeUpdate,
    MeOut,
    PolicyCheckIn,
    PolicyCheckOut,
    PolicyIn,
    PolicyUpdate,
    SetupOut,
    SpendLine,
    SpendReport,
)

router = APIRouter(prefix="/v1/corporate", tags=["corporate"])
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=255)]
ApprovalStatus = Literal["pending", "approved", "rejected", "expired", "cancelled"]


@router.get("/me", response_model=MeOut, summary="My traveller profile and what I can do here")
async def me(principal: CurrentPrincipal, uow: Uow) -> MeOut:
    agent = await require_corporate(uow)
    row = await employees.my_employee_row(uow, agent)
    approvals = await trips.list_approvals(uow, agent, status="pending", mine=False)
    return MeOut(
        company_name=agent.partner_name, currency=agent.currency,
        employee=employees.to_out(row) if row else None,
        can_book_for_others=await can(uow, agent, "bookings.create"),
        can_approve=await can(uow, agent, "corporate.approve"),
        can_manage=await can(uow, agent, "corporate.policies_manage"),
        pending_approvals=sum(1 for a in approvals if a.can_decide))


# ------------------------------------------------------------------ set-up --
@router.get("/setup", response_model=SetupOut,
            summary="Cost centres, policies, departments, approval rules and company users")
async def get_setup(principal: CurrentPrincipal, uow: Uow) -> SetupOut:
    agent = await require_corporate(uow)
    return await setup.get_setup(uow, agent)


@router.post("/cost-centres", status_code=201, response_model=SetupOut, summary="Add a cost centre")
async def add_cost_centre(body: CostCentreIn, principal: CurrentPrincipal, uow: Uow) -> SetupOut:
    agent = await require_manage(uow)
    await setup.create_cost_centre(uow, agent, body)
    return await setup.get_setup(uow, agent)


@router.patch("/cost-centres/{cost_centre_id}", response_model=SetupOut, summary="Rename or close a cost centre")
async def edit_cost_centre(cost_centre_id: UUID, body: CostCentreUpdate, principal: CurrentPrincipal,
                           uow: Uow) -> SetupOut:
    agent = await require_manage(uow)
    await setup.update_cost_centre(uow, agent, cost_centre_id, body)
    return await setup.get_setup(uow, agent)


@router.post("/policies", status_code=201, response_model=SetupOut, summary="Add a travel policy")
async def add_policy(body: PolicyIn, principal: CurrentPrincipal, uow: Uow) -> SetupOut:
    agent = await require_manage(uow)
    await setup.create_policy(uow, agent, body)
    return await setup.get_setup(uow, agent)


@router.put("/policies/{policy_id}", response_model=SetupOut, summary="Replace a travel policy")
async def edit_policy(policy_id: UUID, body: PolicyUpdate, principal: CurrentPrincipal, uow: Uow) -> SetupOut:
    agent = await require_manage(uow)
    await setup.update_policy(uow, agent, policy_id, body)
    return await setup.get_setup(uow, agent)


@router.post("/departments", status_code=201, response_model=SetupOut, summary="Add a department")
async def add_department(body: DepartmentIn, principal: CurrentPrincipal, uow: Uow) -> SetupOut:
    agent = await require_manage(uow)
    await setup.create_department(uow, agent, body)
    return await setup.get_setup(uow, agent)


@router.put("/departments/{department_id}", response_model=SetupOut, summary="Replace a department")
async def edit_department(department_id: UUID, body: DepartmentUpdate, principal: CurrentPrincipal,
                          uow: Uow) -> SetupOut:
    agent = await require_manage(uow)
    await setup.update_department(uow, agent, department_id, body)
    return await setup.get_setup(uow, agent)


@router.post("/approval-rules", status_code=201, response_model=SetupOut, summary="Add an approval rule")
async def add_rule(body: ApprovalRuleIn, principal: CurrentPrincipal, uow: Uow) -> SetupOut:
    agent = await require_manage(uow)
    await setup.create_rule(uow, agent, body)
    return await setup.get_setup(uow, agent)


@router.put("/approval-rules/{rule_id}", response_model=SetupOut, summary="Replace or archive an approval rule")
async def edit_rule(rule_id: UUID, body: ApprovalRuleUpdate, principal: CurrentPrincipal, uow: Uow) -> SetupOut:
    agent = await require_manage(uow)
    await setup.update_rule(uow, agent, rule_id, body)
    return await setup.get_setup(uow, agent)


# --------------------------------------------------------------- employees --
@router.get("/employees", response_model=list[EmployeeOut], summary="The company's travellers")
async def list_employees(principal: CurrentPrincipal, uow: Uow, q: str | None = Query(None, max_length=100),
                         include_inactive: bool = False) -> list[EmployeeOut]:
    agent = await require_corporate(uow)
    return await employees.list_employees(uow, agent, q, include_inactive)


@router.post("/employees", status_code=201, response_model=EmployeeOut, summary="Add an employee")
async def add_employee(body: EmployeeIn, principal: CurrentPrincipal, uow: Uow) -> EmployeeOut:
    agent = await require_manage(uow)
    return await employees.create_employee(uow, agent, body)


@router.get("/employees/{employee_id}", response_model=EmployeeOut, summary="An employee")
async def get_employee(employee_id: UUID, principal: CurrentPrincipal, uow: Uow) -> EmployeeOut:
    agent = await require_corporate(uow)
    row = await employees.employee_row(uow, agent.partner_id, employee_id)
    if row.user_id != agent.user_id and not await employees.can_see_people(uow, agent):
        raise NotFound("Employee not found")
    return employees.to_out(row)


@router.put("/employees/{employee_id}", response_model=EmployeeOut,
            summary="Replace an employee's details (an empty passport number keeps the stored one)")
async def edit_employee(employee_id: UUID, body: EmployeeUpdate, principal: CurrentPrincipal,
                        uow: Uow) -> EmployeeOut:
    agent = await require_manage(uow)
    return await employees.update_employee(uow, agent, employee_id, body)


# ------------------------------------------------------------------- trips --
@router.post("/policy-check", response_model=PolicyCheckOut,
             summary="Check an offer against the traveller's policy and approval rules (no booking is made)")
async def policy_check(body: PolicyCheckIn, request: Request, principal: CurrentPrincipal,
                       uow: Uow) -> PolicyCheckOut:
    agent = await require_corporate(uow)
    return await trips.policy_check(uow, request, agent, body.offer_id, body.employee_id)


@router.post("/trips", status_code=201, response_model=BookingOut,
             summary="Book a trip for an employee: held for approval when a rule applies, else paid on account")
async def create_trip(body: CorporateBookingCreate, request: Request, principal: CurrentPrincipal, uow: Uow,
                      idempotency_key: IdempotencyKey) -> JSONResponse:
    agent = await require_corporate(uow)

    async def handler() -> tuple[int, BookingOut]:
        return 201, await trips.create_trip(uow, request, agent, body)

    return await run_idempotent(uow, request, scope="POST /v1/corporate/trips", payload=body, handler=handler)


# --------------------------------------------------------------- approvals --
@router.get("/approvals", response_model=list[ApprovalSummary],
            summary="Approval requests I can decide, and my own (mine=true: all my trips, approval needed or not)")
async def list_approvals(principal: CurrentPrincipal, uow: Uow, status: ApprovalStatus | None = None,
                         mine: bool = False) -> list[ApprovalSummary]:
    agent = await require_corporate(uow)
    return await trips.list_approvals(uow, agent, status=status, mine=mine)


@router.get("/approvals/{approval_id}", response_model=ApprovalSummary, summary="An approval request")
async def get_approval(approval_id: UUID, principal: CurrentPrincipal, uow: Uow) -> ApprovalSummary:
    agent = await require_corporate(uow)
    return await trips.get_approval(uow, agent, approval_id)


@router.post("/approvals/{approval_id}/decision", response_model=ApprovalSummary,
             summary="Approve (the trip is then paid on account and booked) or reject")
async def decide(approval_id: UUID, body: ApprovalDecision, request: Request, principal: CurrentPrincipal,
                 uow: Uow) -> ApprovalSummary:
    agent = await require_corporate(uow)
    return await trips.decide(uow, request, agent, approval_id, body)


@router.post("/approvals/{approval_id}/withdraw", response_model=ApprovalSummary,
             summary="Withdraw my request; the held booking is cancelled")
async def withdraw(approval_id: UUID, principal: CurrentPrincipal, uow: Uow) -> ApprovalSummary:
    agent = await require_corporate(uow)
    return await trips.withdraw(uow, agent, approval_id)


# ------------------------------------------------------------------- spend --
@router.get("/spend", response_model=SpendReport, summary="Booked spend by cost centre and project")
async def spend(principal: CurrentPrincipal, uow: Uow, date_from: date | None = Query(None, alias="from"),
                date_to: date | None = Query(None, alias="to"), format: Format = "json"):
    agent = await require_corporate(uow)
    today = datetime.now(UTC).date()
    date_to = date_to or today
    date_from = date_from or date_to.replace(day=1)
    if date_from > date_to or date_to - date_from > timedelta(days=366):
        raise Unprocessable("Choose a range of up to one year", extra={"code": "bad_range"})
    report = await trips.spend(uow, agent, date_from, date_to)
    return csv_response(report.lines, f"spend-{date_from}-{date_to}.csv", SpendLine) if format == "csv" else report
