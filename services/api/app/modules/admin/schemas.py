from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

ScopeType = Literal["platform", "tenant", "partner", "branch", "team"]


class RoleAssignmentCreate(BaseModel):
    user_id: UUID
    role_code: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    scope_type: ScopeType
    scope_id: UUID | None = None
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def _scope_id_matches(self) -> "RoleAssignmentCreate":
        if (self.scope_type == "platform") != (self.scope_id is None):
            raise ValueError("scope_id is required for non-platform scopes and must be empty for platform")
        return self


class RoleAssignment(BaseModel):
    id: UUID
    user_id: UUID
    role_code: str
    scope_type: ScopeType
    scope_id: UUID | None
    granted_by: UUID | None
    granted_at: datetime
    expires_at: datetime | None


class AuditLogEntry(BaseModel):
    id: int
    occurred_at: datetime
    tenant_id: UUID | None
    actor_user_id: UUID | None
    actor_type: str | None
    action: str
    resource_type: str
    resource_id: str | None
    correlation_id: str | None
    before_data: Any | None
    after_data: Any | None
    metadata: dict[str, Any]
    ip_address: str | None = None
    user_agent: str | None = None
    actor_api_client_id: UUID | None = None
    actor_name: str | None = Field(None, description="Only when the caller may see the actor's profile")
    actor_email: str | None = None
    tenant_name: str | None = None


class AuditFacet(BaseModel):
    resource_type: str
    entries: int
    actions: list[str]


class AuditTenant(BaseModel):
    id: UUID
    name: str


class AuditFacets(BaseModel):
    resource_types: list[AuditFacet]
    tenants: list[AuditTenant]
