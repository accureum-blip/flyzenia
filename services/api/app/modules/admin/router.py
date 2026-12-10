from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse

from app.core.auth import CurrentPrincipal
from app.core.db import Uow
from app.core.idempotency import run_idempotent
from app.core.permissions import require_permission_anywhere
from app.modules.admin import service
from app.modules.admin.schemas import AuditLogEntry, RoleAssignment, RoleAssignmentCreate

router = APIRouter(prefix="/v1/admin", tags=["admin"])


@router.post("/role-assignments", status_code=201, response_model=RoleAssignment,
             summary="Assign a role to a user at a scope (idempotent)")
async def create_role_assignment(
    body: RoleAssignmentCreate,
    request: Request,
    principal: CurrentPrincipal,
    uow: Uow,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=255)],
) -> JSONResponse:
    async def handler() -> tuple[int, RoleAssignment]:
        return 201, await service.assign_role(uow, body)

    return await run_idempotent(uow, request, scope="POST /v1/admin/role-assignments",
                                payload=body, handler=handler)


@router.delete("/role-assignments/{assignment_id}", response_model=RoleAssignment,
               summary="Revoke a role assignment")
async def delete_role_assignment(assignment_id: UUID, principal: CurrentPrincipal, uow: Uow) -> RoleAssignment:
    return await service.revoke_role(uow, assignment_id)


@router.get("/audit-logs", response_model=list[AuditLogEntry], summary="Audit history visible to the caller")
async def list_audit_logs(
    principal: CurrentPrincipal,
    uow: Uow,
    resource_type: str | None = None,
    resource_id: str | None = None,
    before_id: int | None = Query(None, description="Keyset pagination: return entries with id < before_id"),
    limit: int = Query(50, ge=1, le=200),
) -> list[AuditLogEntry]:
    await require_permission_anywhere(uow, "audit.read")
    # User context: RLS restricts rows to the caller's permitted scopes.
    rows = await uow.execute(
        """
        select id, occurred_at, tenant_id, actor_user_id, actor_type, action, resource_type, resource_id,
               correlation_id, before_data, after_data, metadata
        from public.audit_logs
        where (cast(:rt as text) is null or resource_type = :rt)
          and (cast(:rid as text) is null or resource_id = :rid)
          and (cast(:before_id as bigint) is null or id < :before_id)
        order by id desc
        limit :limit
        """,
        {"rt": resource_type, "rid": resource_id, "before_id": before_id, "limit": limit},
    )
    return [AuditLogEntry(**r._mapping) for r in rows]
