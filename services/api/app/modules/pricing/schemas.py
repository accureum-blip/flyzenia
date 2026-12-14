from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

IATA = r"^[A-Z]{3}$"


class RuleConditions(BaseModel):
    """All given conditions must match the offer."""

    origin: str | None = Field(None, pattern=IATA)
    destination: str | None = Field(None, pattern=IATA)
    carrier: str | None = Field(None, pattern=r"^[A-Z0-9]{2}$", description="Validating carrier")
    cabin: Literal["economy", "premium_economy", "business", "first"] | None = None
    fare_brand: str | None = Field(None, max_length=40)
    provider: str | None = Field(None, max_length=40)


class RuleIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    product: Literal["flight", "hotel", "car", "cruise"] = Field(
        "flight", description="What the rule prices; each product has its own rules")
    percent: Decimal = Field(Decimal(0), ge=0, le=100, decimal_places=4)
    fixed_amount: Decimal = Field(Decimal(0), ge=0, le=Decimal("10000"), decimal_places=2)
    per_passenger: bool = False
    conditions: RuleConditions = Field(default_factory=RuleConditions)
    priority: int = Field(100, ge=1, le=1000, description="Lower wins among equally specific rules")
    effective_from: datetime | None = Field(None, description="Default: now")
    effective_to: datetime | None = None

    @model_validator(mode="after")
    def _check(self) -> "RuleIn":
        if self.percent == 0 and self.fixed_amount == 0:
            raise ValueError("give a percent or a fixed amount")
        if self.effective_to and self.effective_from and self.effective_to <= self.effective_from:
            raise ValueError("effective_to must be after effective_from")
        c = self.conditions
        if self.product != "flight" and (c.carrier or c.cabin or c.fare_brand):
            raise ValueError("airline, cabin and fare brand conditions are for flights only")
        return self


class ProfileRuleIn(RuleIn):
    kind: Literal["markup", "service_fee", "negotiated_discount", "commission"]


class RuleOut(BaseModel):
    id: UUID
    name: str
    kind: str
    product: str = "flight"
    percent: Decimal
    fixed_amount: Decimal
    currency: str
    per_passenger: bool
    conditions: dict[str, str]
    priority: int
    effective_from: datetime
    effective_to: datetime | None
    is_active: bool
    in_force: bool
    created_at: datetime
    created_by_name: str | None


class ProfileIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(None, max_length=1000)


class ProfileUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=120)
    description: str | None = Field(None, max_length=1000)
    status: Literal["active", "archived"] | None = None


class ProfilePartner(BaseModel):
    id: UUID
    partner_code: str | None
    legal_name: str


class ProfileSummary(BaseModel):
    id: UUID
    name: str
    description: str | None
    status: str
    rule_count: int
    partner_count: int
    created_at: datetime


class ProfileOut(ProfileSummary):
    rules: list[RuleOut]
    partners: list[ProfilePartner]


class ProfileAssignment(BaseModel):
    pricing_profile_id: UUID | None = Field(description="null: the partner gets platform default B2B pricing")
