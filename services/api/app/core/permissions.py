"""Authorisation helpers. Permission data lives in Postgres (app.has_permission)."""

from typing import Any
from uuid import UUID

from app.core.config import get_settings
from app.core.db import UnitOfWork
from app.core.errors import Forbidden, Unauthenticated


async def require_permission(
    uow: UnitOfWork,
    permission: str,
    scope_type: str = "platform",
    scope_id: UUID | str | None = None,
) -> None:
    """Raise Forbidden unless the caller holds `permission` at the scope (or platform-wide)."""
    if uow.principal is None:
        raise Unauthenticated()
    enforce_staff_mfa(uow)
    if not await uow.has_permission(permission, scope_type, scope_id):
        raise Forbidden(f"Missing permission '{permission}'")


async def require_permission_anywhere(uow: UnitOfWork, permission: str) -> None:
    """For list endpoints where RLS narrows the rows: the caller needs the permission in some scope."""
    if uow.principal is None:
        raise Unauthenticated()
    enforce_staff_mfa(uow)
    result = await uow.execute(
        "select exists (select 1 from app.my_permissions() where permission_code = :p)", {"p": permission}
    )
    if not result.scalar():
        raise Forbidden(f"Missing permission '{permission}'")


def enforce_staff_mfa(uow: UnitOfWork) -> None:
    p = uow.principal
    if p is not None and p.is_platform_staff and get_settings().require_mfa_for_staff and p.aal != "aal2":
        raise Forbidden("Multi-factor authentication is required for staff access",
                        extra={"code": "mfa_required"})


async def my_permissions(uow: UnitOfWork) -> list[dict[str, Any]]:
    rows = await uow.execute(
        "select permission_code, scope_type::text as scope_type, scope_id from app.my_permissions() "
        "order by permission_code, scope_type"
    )
    return [dict(r._mapping) for r in rows]
