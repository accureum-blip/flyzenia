from datetime import date, datetime
from decimal import Decimal
from typing import ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.core.money import CurrencyAmounts
from app.modules.bookings.schemas import ContactIn

Cabin = Literal["economy", "premium_economy", "business", "first"]
Status = Literal["active", "closed"]


# ---------------------------------------------------------------- set-up --
class CostCentreIn(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9._-]{1,30}$")
    name: str = Field(min_length=2, max_length=120)


class CostCentreUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=120)
    status: Status | None = None


class CostCentreOut(BaseModel):
    id: UUID
    code: str
    name: str
    status: str


class PolicyIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    is_default: bool = False
    max_cabin: Cabin = "economy"
    long_haul_minutes: int | None = Field(None, ge=60, le=1440,
                                          description="Journeys at least this long may use long_haul_max_cabin")
    long_haul_max_cabin: Cabin | None = None
    max_fare_amount: Decimal | None = Field(None, gt=0, decimal_places=2,
                                            description="Per traveller, in the company's currency")
    min_advance_days: int | None = Field(None, ge=0, le=365)
    refundable_only: bool = False
    blocked_carriers: list[str] = Field(default_factory=list, max_length=50)
    notes: str | None = Field(None, max_length=1000)

    @model_validator(mode="after")
    def _check(self) -> "PolicyIn":
        if (self.long_haul_minutes is None) != (self.long_haul_max_cabin is None):
            raise ValueError("give both long_haul_minutes and long_haul_max_cabin, or neither")
        self.blocked_carriers = sorted({c.strip().upper() for c in self.blocked_carriers if c.strip()})
        if any(len(c) != 2 for c in self.blocked_carriers):
            raise ValueError("blocked_carriers are 2-character airline codes")
        return self


class PolicyUpdate(PolicyIn):
    status: Literal["active", "archived"] = "active"


class PolicyOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("max_fare_amount",)
    id: UUID
    name: str
    is_default: bool
    status: str
    currency: str
    max_cabin: str
    long_haul_minutes: int | None
    long_haul_max_cabin: str | None
    max_fare_amount: Decimal | None
    min_advance_days: int | None
    refundable_only: bool
    blocked_carriers: list[str]
    notes: str | None


class DepartmentIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    cost_centre_id: UUID | None = None
    policy_id: UUID | None = Field(None, description="null: the company's default policy")
    approver_user_id: UUID | None = Field(None, description="Approves for this department (a company user)")


class DepartmentUpdate(DepartmentIn):
    status: Status = "active"


class DepartmentOut(BaseModel):
    id: UUID
    name: str
    status: str
    cost_centre_id: UUID | None
    cost_centre_code: str | None
    policy_id: UUID | None
    policy_name: str | None
    approver_user_id: UUID | None
    approver_name: str | None
    employee_count: int


class ApprovalRuleIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    department_id: UUID | None = Field(None, description="null: every department")
    trigger: Literal["always", "out_of_policy", "amount_over"]
    amount_threshold: Decimal | None = Field(None, gt=0, decimal_places=2)
    approver: Literal["line_manager", "department_approver", "user", "any_approver"]
    approver_user_id: UUID | None = None
    priority: int = Field(100, ge=1, le=1000, description="Lower is checked first")

    @model_validator(mode="after")
    def _check(self) -> "ApprovalRuleIn":
        if (self.trigger == "amount_over") != (self.amount_threshold is not None):
            raise ValueError("amount_threshold is required for amount_over, and only for it")
        if (self.approver == "user") != (self.approver_user_id is not None):
            raise ValueError("approver_user_id is required when approver is 'user', and only then")
        return self


class ApprovalRuleUpdate(ApprovalRuleIn):
    status: Literal["active", "archived"] = "active"


class ApprovalRuleOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("amount_threshold",)
    id: UUID
    name: str
    status: str
    currency: str
    department_id: UUID | None
    department_name: str | None
    trigger: str
    amount_threshold: Decimal | None
    approver: str
    approver_user_id: UUID | None
    approver_name: str | None
    priority: int


class CompanyUser(BaseModel):
    """A company user who can be named as an approver."""

    user_id: UUID
    name: str
    email: str
    can_approve: bool


class SetupOut(BaseModel):
    partner_id: UUID
    company_name: str
    currency: str
    can_manage: bool
    cost_centres: list[CostCentreOut]
    policies: list[PolicyOut]
    departments: list[DepartmentOut]
    approval_rules: list[ApprovalRuleOut]
    users: list[CompanyUser]


# ------------------------------------------------------------- employees --
class EmployeeIn(BaseModel):
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    title: Literal["mr", "ms", "mrs", "mx", "dr", "miss", "mstr"] | None = None
    given_name: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-zÀ-ÖØ-öø-ÿ' -]+$")
    family_name: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-zÀ-ÖØ-öø-ÿ' -]+$")
    date_of_birth: date | None = None
    gender: Literal["female", "male", "unspecified"] = "unspecified"
    nationality: str | None = Field(None, pattern=r"^[A-Z]{2}$")
    document_number: str | None = Field(None, min_length=5, max_length=20, pattern=r"^[A-Za-z0-9]+$",
                                        description="Passport number; stored encrypted")
    document_expiry: date | None = None
    employee_number: str | None = Field(None, max_length=40)
    job_title: str | None = Field(None, max_length=120)
    department_id: UUID | None = None
    cost_centre_id: UUID | None = Field(None, description="Overrides the department's cost centre")
    policy_id: UUID | None = Field(None, description="Overrides the department's policy")
    manager_employee_id: UUID | None = None
    link_user: bool = Field(True, description="Link to the company user with this email, if there is one")


class EmployeeUpdate(EmployeeIn):
    status: Literal["active", "inactive"] = "active"
    document_number: str | None = Field(None, min_length=5, max_length=20, pattern=r"^[A-Za-z0-9]+$",
                                        description="Leave empty to keep the stored passport number")


class EmployeeOut(BaseModel):
    id: UUID
    email: str
    title: str | None
    given_name: str
    family_name: str
    date_of_birth: date | None
    gender: str
    nationality: str | None
    document_number_masked: str | None
    document_expiry: date | None
    employee_number: str | None
    job_title: str | None
    status: str
    user_id: UUID | None
    department_id: UUID | None
    department_name: str | None
    cost_centre_id: UUID | None
    cost_centre_code: str | None = Field(description="Effective: the employee's own or the department's")
    policy_id: UUID | None
    policy_name: str | None = Field(description="Effective: own, department's or the company default")
    own_cost_centre_id: UUID | None = Field(description="The employee's own override, if any")
    own_policy_id: UUID | None = Field(description="The employee's own override, if any")
    manager_employee_id: UUID | None
    manager_name: str | None


class MeOut(BaseModel):
    company_name: str
    currency: str
    employee: EmployeeOut | None
    can_book_for_others: bool
    can_approve: bool
    can_manage: bool
    pending_approvals: int


# ---------------------------------------------------------- booking flow --
class PolicyCheckIn(BaseModel):
    offer_id: UUID
    employee_id: UUID | None = Field(None, description="Default: the caller's own employee record")


class ViolationOut(BaseModel):
    code: str
    message: str


class PolicyCheckOut(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("total_amount",)
    employee_id: UUID
    employee_name: str
    policy_name: str | None
    in_policy: bool
    violations: list[ViolationOut]
    approval_required: bool
    approval_rule: str | None
    approver_name: str | None = Field(description="null with approval_required: any company approver")
    payment: str = Field(description="How the trip will be paid: credit, wallet or card")
    currency: str
    total_amount: Decimal


class AllocationIn(BaseModel):
    cost_centre_id: UUID
    percent: Decimal = Field(gt=0, le=100, decimal_places=2)
    project_code: str | None = Field(None, pattern=r"^[A-Za-z0-9._-]{1,40}$")


class CorporateBookingCreate(BaseModel):
    offer_id: UUID
    expected_total: Decimal
    employee_id: UUID | None = Field(None, description="Default: the caller's own employee record")
    reason: str | None = Field(None, max_length=500, description="Business reason; required when out of policy")
    allocations: list[AllocationIn] | None = Field(
        None, max_length=10, description="Split across cost centres (must total 100); default: the employee's")
    contact: ContactIn | None = Field(None, description="Default: the employee's email")

    @model_validator(mode="after")
    def _check(self) -> "CorporateBookingCreate":
        if self.allocations is not None:
            if sum(a.percent for a in self.allocations) != 100:
                raise ValueError("allocations must total 100 %")
            keys = [(a.cost_centre_id, a.project_code) for a in self.allocations]
            if len(set(keys)) != len(keys):
                raise ValueError("each cost centre and project may appear once")
        return self


class ApprovalSummary(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("total_amount",)
    id: UUID
    booking_id: UUID
    booking_reference: str
    booking_status: str
    status: str
    employee_name: str
    department_name: str | None
    route: str
    departure_at: datetime | None
    currency: str
    total_amount: Decimal
    in_policy: bool
    violations: list[ViolationOut]
    traveller_reason: str | None
    requested_by_name: str | None
    approver_name: str | None
    decided_by_name: str | None
    decided_at: datetime | None
    decision_note: str | None
    expires_at: datetime
    created_at: datetime
    can_decide: bool


class ApprovalDecision(BaseModel):
    decision: Literal["approve", "reject"]
    note: str | None = Field(None, max_length=500, description="Required to reject")

    @model_validator(mode="after")
    def _check(self) -> "ApprovalDecision":
        if self.decision == "reject" and not (self.note and self.note.strip()):
            raise ValueError("give a reason when rejecting")
        return self


# ------------------------------------------------------------------ spend --
class SpendLine(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("gross", "refunded", "amount")
    cost_centre_id: UUID
    cost_centre_code: str
    cost_centre_name: str
    project_code: str | None
    trips: int
    cancelled_trips: int = 0
    currency: str
    gross: Decimal = Field(description="Booked, before refunds")
    refunded: Decimal = Field(Decimal(0), description="Came back on cancelled trips")
    amount: Decimal = Field(description="Net spend: gross less refunds")


class SpendReport(CurrencyAmounts, BaseModel):
    money_fields: ClassVar[tuple[str, ...]] = ("total",)
    date_from: date
    date_to: date
    currency: str
    total: Decimal
    lines: list[SpendLine]
