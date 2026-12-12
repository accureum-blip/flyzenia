from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, model_validator

PartnerType = Literal["agency", "corporate", "wholesaler"]
PartnerStatus = Literal["applied", "under_review", "active", "suspended", "rejected", "closed"]
MembershipStatus = Literal["invited", "active", "deactivated"]
PartnerScope = Literal["partner", "branch", "team"]
DocType = Literal["business_registration", "tax_certificate", "iata_certificate", "agreement", "id_proof", "other"]
PaymentMethod = Literal["wallet", "credit", "customer_payment", "invoice"]
RelationshipType = Literal["sub_agent", "sub_reseller", "corporate_client"]
Transition = Literal["start_review", "activate", "reject", "suspend", "reinstate", "close"]

CountryCode = Field(pattern=r"^[A-Z]{2}$")
CurrencyCode = Field(pattern=r"^[A-Z]{3}$")


class Address(BaseModel):
    line1: str | None = Field(None, max_length=200)
    line2: str | None = Field(None, max_length=200)
    city: str | None = Field(None, max_length=100)
    region: str | None = Field(None, max_length=100)
    postal_code: str | None = Field(None, max_length=20)
    country: str | None = Field(None, pattern=r"^[A-Z]{2}$")


# ------------------------------------------------------------------ inputs --
class PartnerApplication(BaseModel):
    """Public application form (blueprint §8.1 step 1)."""
    partner_type: PartnerType
    legal_name: str = Field(min_length=2, max_length=200)
    trading_name: str | None = Field(None, max_length=200)
    country: str = CountryCode
    currency: str = CurrencyCode
    contact_name: str = Field(min_length=2, max_length=120)
    contact_email: EmailStr
    contact_phone: str | None = Field(None, max_length=40)
    website: str | None = Field(None, max_length=200)
    registration_number: str | None = Field(None, max_length=60)
    iata_number: str | None = Field(None, max_length=20)
    address: Address = Field(default_factory=Address)
    message: str | None = Field(None, max_length=2000)


class PartnerCreate(PartnerApplication):
    """Staff-created partner. With invite_owner the contact is invited at once and review starts."""
    invite_owner: bool = True


class PartnerUpdate(BaseModel):
    """Staff edit of partner and profile fields. Omitted fields are unchanged."""
    legal_name: str | None = Field(None, min_length=2, max_length=200)
    trading_name: str | None = Field(None, max_length=200)
    country: str | None = Field(None, pattern=r"^[A-Z]{2}$")
    currency: str | None = Field(None, pattern=r"^[A-Z]{3}$")
    contact_name: str | None = Field(None, min_length=2, max_length=120)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(None, max_length=40)
    website: str | None = Field(None, max_length=200)
    address: Address | None = None
    tax_id: str | None = Field(None, max_length=60)
    registration_number: str | None = Field(None, max_length=60)
    iata_number: str | None = Field(None, max_length=20)
    agreement_reference: str | None = Field(None, max_length=100)
    agreement_signed_at: date | None = None
    risk_rating: Literal["low", "medium", "high"] | None = None
    notes: str | None = Field(None, max_length=5000)


class PartnerProfileUpdate(BaseModel):
    """What a partner may edit about itself."""
    trading_name: str | None = Field(None, max_length=200)
    contact_name: str | None = Field(None, min_length=2, max_length=120)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(None, max_length=40)
    website: str | None = Field(None, max_length=200)
    address: Address | None = None
    tax_id: str | None = Field(None, max_length=60)
    registration_number: str | None = Field(None, max_length=60)
    iata_number: str | None = Field(None, max_length=20)


class PartnerSettingsUpdate(BaseModel):
    branches_enabled: bool = False
    teams_enabled: bool = False
    hierarchy_enabled: bool = False
    allowed_products: list[Literal["flight"]] = ["flight"]
    payment_methods: list[PaymentMethod] = Field(["customer_payment"], min_length=1)
    max_booking_amount: Decimal | None = Field(None, gt=0)
    daily_booking_limit: int | None = Field(None, gt=0)
    require_mfa: bool = False

    @model_validator(mode="after")
    def _teams_need_branches(self) -> "PartnerSettingsUpdate":
        if self.teams_enabled and not self.branches_enabled:
            raise ValueError("teams require branches to be enabled")
        return self


class TransitionRequest(BaseModel):
    action: Transition
    reason: str | None = Field(None, max_length=1000)


class DocumentReview(BaseModel):
    status: Literal["approved", "rejected"]
    note: str | None = Field(None, max_length=1000)


class RelationshipCreate(BaseModel):
    child_partner_id: UUID
    relationship_type: RelationshipType


class InvitationCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    job_title: str | None = Field(None, max_length=120)
    role_code: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    scope_type: PartnerScope = "partner"
    scope_id: UUID | None = Field(None, description="Branch or team id; omit for partner scope")

    @model_validator(mode="after")
    def _scope(self) -> "InvitationCreate":
        if (self.scope_type == "partner") != (self.scope_id is None):
            raise ValueError("scope_id is required for branch/team scope and must be empty for partner scope")
        return self


class BranchCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    code: str | None = Field(None, max_length=20)
    address: Address = Field(default_factory=Address)


class BranchUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=120)
    code: str | None = Field(None, max_length=20)
    address: Address | None = None
    status: Literal["active", "closed"] | None = None


class TeamCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)


class TeamUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=120)
    status: Literal["active", "closed"] | None = None


# ----------------------------------------------------------------- outputs --
class PartnerSummary(BaseModel):
    id: UUID
    partner_code: str
    partner_type: PartnerType
    legal_name: str
    trading_name: str | None
    status: PartnerStatus
    country: str
    currency: str
    created_via: str
    created_at: datetime
    contact_email: str | None = None
    parent_partner_id: UUID | None = None


class PartnerProfile(BaseModel):
    contact_name: str
    contact_email: str
    contact_phone: str | None
    website: str | None
    address: Address
    tax_id: str | None
    registration_number: str | None
    iata_number: str | None
    agreement_reference: str | None
    agreement_signed_at: date | None


class StaffPartnerProfile(PartnerProfile):
    risk_rating: str | None
    notes: str | None


class PartnerSettings(BaseModel):
    branches_enabled: bool
    teams_enabled: bool
    hierarchy_enabled: bool
    allowed_products: list[str]
    payment_methods: list[str]
    max_booking_amount: Decimal | None
    daily_booking_limit: int | None
    require_mfa: bool
    pricing_profile_id: UUID | None = Field(None, description="Set with PUT /v1/admin/partners/{id}/pricing-profile")


class Team(BaseModel):
    id: UUID
    branch_id: UUID
    name: str
    status: str


class Branch(BaseModel):
    id: UUID
    name: str
    code: str | None
    address: Address
    status: str
    teams: list[Team]


class MemberRole(BaseModel):
    assignment_id: UUID
    role_code: str
    role_name: str
    scope_type: PartnerScope
    scope_id: UUID
    scope_name: str | None


class Member(BaseModel):
    user_id: UUID
    email: str | None
    full_name: str | None
    job_title: str | None
    status: MembershipStatus
    invited_at: datetime
    activated_at: datetime | None
    roles: list[MemberRole]


class Invitation(BaseModel):
    id: UUID
    user_id: UUID
    email: str
    role_code: str
    scope_type: PartnerScope
    scope_id: UUID
    status: Literal["pending", "accepted", "revoked", "declined"]
    created_at: datetime
    accepted_at: datetime | None
    existing_account: bool = Field(False, description="Invited an email that already had an account; it is linked "
                                                      "only when the person accepts")


class Document(BaseModel):
    id: UUID
    doc_type: DocType
    file_name: str
    content_type: str
    size_bytes: int
    status: Literal["pending", "approved", "rejected"]
    review_note: str | None
    reviewed_at: datetime | None
    created_at: datetime
    scan_status: Literal["clean", "not_scanned"] = Field(
        "not_scanned", description="clean: passed the malware scan; not_scanned: uploaded before scanning existed "
                                   "or with scanning off")
    scanned_at: datetime | None = None


class Relationship(BaseModel):
    id: UUID
    parent_partner_id: UUID
    parent_name: str
    child_partner_id: UUID
    child_name: str
    relationship_type: RelationshipType
    status: str
    created_at: datetime
    account_reference: str | None = Field(None, description="The parent's reference for the child")
    terms_markup_percent: Decimal | None = Field(None, description="Current reseller terms set by the parent")
    terms_markup_fixed: Decimal | None = None
    terms_per_passenger: bool | None = None
    terms_overrides: int = Field(0, description="Carrier/route-specific rates in the current terms")


class OnboardingStep(BaseModel):
    key: str
    label: str
    done: bool


class PartnerDetail(PartnerSummary):
    status_reason: str | None
    approved_at: datetime | None
    profile: StaffPartnerProfile
    settings: PartnerSettings
    branches: list[Branch]
    members: list[Member]
    invitations: list[Invitation]
    documents: list[Document]
    relationships: list[Relationship]
    onboarding: list[OnboardingStep]


class MyPartner(PartnerSummary):
    """The caller's own partner, as the partner sees it (no internal notes or risk rating)."""
    status_reason: str | None
    profile: PartnerProfile
    settings: PartnerSettings
    membership_status: MembershipStatus
    my_roles: list[MemberRole]
    onboarding: list[OnboardingStep]
    can_manage_profile: bool
    can_manage_organisation: bool
    can_manage_users: bool


class DownloadLink(BaseModel):
    url: str
    expires_in: int


class ApplicationReceipt(BaseModel):
    status: Literal["received"] = "received"
