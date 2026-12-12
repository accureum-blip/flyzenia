from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse

from app.core.auth import CurrentPrincipal
from app.core.db import Uow
from app.core.idempotency import run_idempotent
from app.core.permissions import require_permission_anywhere
from app.modules.admin import service
from app.modules.admin.schemas import (
    AuditFacet,
    AuditFacets,
    AuditLogEntry,
    AuditTenant,
    RoleAssignment,
    RoleAssignmentCreate,
)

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
    action: str | None = Query(None, max_length=100, description="Exact action, or a prefix ending in '.'"),
    actor_user_id: UUID | None = None,
    tenant_id: UUID | None = None,
    q: str | None = Query(None, max_length=100, description="Action, resource id or correlation id contains"),
    date_from: date | None = Query(None, alias="from"),
    date_to: date | None = Query(None, alias="to", description="Inclusive"),
    before_id: int | None = Query(None, description="Keyset pagination: return entries with id < before_id"),
    limit: int = Query(50, ge=1, le=200),
) -> list[AuditLogEntry]:
    await require_permission_anywhere(uow, "audit.read")
    # User context: RLS restricts rows to the caller's permitted scopes, and names to the profiles and tenants the
    # caller may see (a brand admin sees "platform staff" rather than a staff member's name).
    rows = await uow.execute(
        """
        select l.id, l.occurred_at, l.tenant_id, l.actor_user_id, l.actor_type, l.action, l.resource_type,
               l.resource_id, l.correlation_id, l.before_data, l.after_data, l.metadata,
               host(l.ip_address) as ip_address, l.user_agent, l.actor_api_client_id,
               u.full_name as actor_name, u.email::text as actor_email, t.name as tenant_name
        from public.audit_logs l
        left join public.user_profiles u on u.id = l.actor_user_id
        left join public.tenants t on t.id = l.tenant_id
        where (cast(:rt as text) is null or l.resource_type = cast(:rt as text))
          and (cast(:rid as text) is null or l.resource_id = cast(:rid as text))
          and (cast(:action as text) is null or l.action = cast(:action as text)
               or (right(cast(:action as text), 1) = '.' and l.action like cast(:action as text) || '%'))
          and (cast(:actor as uuid) is null or l.actor_user_id = cast(:actor as uuid))
          and (cast(:tenant as uuid) is null or l.tenant_id = cast(:tenant as uuid))
          and (cast(:q as text) is null or l.action ilike '%' || cast(:q as text) || '%'
               or l.resource_id ilike '%' || cast(:q as text) || '%'
               or l.correlation_id = cast(:q as text))
          and (cast(:dfrom as date) is null or l.occurred_at >= cast(:dfrom as date))
          and (cast(:dto as date) is null or l.occurred_at < cast(:dto as date) + 1)
          and (cast(:before_id as bigint) is null or l.id < cast(:before_id as bigint))
        order by l.id desc
        limit :limit
        """,
        {
            "rt": resource_type, "rid": resource_id, "action": action,
            "actor": str(actor_user_id) if actor_user_id else None,
            "tenant": str(tenant_id) if tenant_id else None,
            "q": q.strip() if q and q.strip() else None,
            "dfrom": date_from, "dto": date_to, "before_id": before_id, "limit": limit,
        },
    )
    return [AuditLogEntry(**r._mapping) for r in rows]


@router.get("/audit-logs/facets", response_model=AuditFacets, summary="Resource types, actions and brands to filter by")
async def audit_facets(principal: CurrentPrincipal, uow: Uow) -> AuditFacets:
    await require_permission_anywhere(uow, "audit.read")
    types = (await uow.execute(
        """select resource_type, count(*) as n, array_agg(distinct action order by action) as actions
           from public.audit_logs group by 1 order by 1""")).all()
    tenants = (await uow.execute(
        """select t.id, t.name from public.tenants t
           where exists (select 1 from public.audit_logs l where l.tenant_id = t.id) order by t.kind, t.name""")).all()
    return AuditFacets(resource_types=[AuditFacet(resource_type=r.resource_type, entries=r.n, actions=list(r.actions))
                                       for r in types],
                       tenants=[AuditTenant(id=t.id, name=t.name) for t in tenants])
