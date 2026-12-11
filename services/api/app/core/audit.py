"""Audit trail (blueprint §6.3, §14). Rows are written in the caller's transaction."""

import json
from typing import Any

from app.core.context import get_request_info
from app.core.db import UnitOfWork
from app.core.logging import get_logger, redact

log = get_logger(__name__)


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(redact(value), default=str)


async def record(
    uow: UnitOfWork,
    *,
    action: str,
    resource_type: str,
    resource_id: Any = None,
    tenant_id: Any = None,
    before: Any = None,
    after: Any = None,
    metadata: dict[str, Any] | None = None,
    actor_type: str | None = None,
) -> None:
    info = get_request_info()
    p = uow.principal
    api_client = uow.api_client_id
    async with uow.system():
        await uow.execute(
            """
            insert into public.audit_logs (
              tenant_id, actor_user_id, actor_type, actor_api_client_id, action, resource_type, resource_id,
              correlation_id, ip_address, user_agent, before_data, after_data, metadata)
            values (
              cast(:tenant_id as uuid), cast(:actor_user_id as uuid), :actor_type, cast(:api_client as uuid),
              :action, :resource_type,
              :resource_id, :correlation_id, cast(:ip as inet), :ua,
              cast(:before as jsonb), cast(:after as jsonb), cast(:metadata as jsonb))
            """,
            {
                "tenant_id": str(tenant_id or (p.tenant_id if p else None) or "") or None,
                "actor_user_id": str(p.user_id) if p else None,
                "actor_type": actor_type or (p.actor_type if p else "api_client" if api_client else "system"),
                "api_client": str(api_client) if api_client else None,
                "action": action,
                "resource_type": resource_type,
                "resource_id": None if resource_id is None else str(resource_id),
                "correlation_id": info.correlation_id,
                "ip": info.ip_address,
                "ua": info.user_agent,
                "before": _json(before),
                "after": _json(after),
                "metadata": _json(metadata or {}),
            },
        )
    log.info("audit", action=action, resource_type=resource_type, resource_id=str(resource_id))
