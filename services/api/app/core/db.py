"""Database access with tenant-aware RLS context.

Every request gets one connection and one transaction (a UnitOfWork):

* User context (default for authenticated requests): the transaction runs as
  the `authenticated` role with the caller's verified JWT claims, so Postgres
  RLS limits what the backend's own queries can read (blueprint §14).
* System context (`async with uow.system():`): switches back to the backend's
  owner role for writes and backend-only tables. Use it only after the service
  layer has authorised the action, and audit it.

Both contexts share the same transaction, so business writes, audit rows and
idempotency records commit or roll back together.
"""

import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy import text
from sqlalchemy.engine import Result
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.auth import OptionalPrincipal, Principal
from app.core.config import Settings, get_settings
from app.core.context import get_request_info
from app.core.logging import get_logger

log = get_logger(__name__)
AfterCommit = Callable[[], Awaitable[None]]


def build_engine(settings: Settings, *, for_worker: bool = False) -> AsyncEngine:
    connect_args: dict[str, Any] = {"server_settings": {"application_name": settings.service_name}}
    if settings.database_uses_txn_pooler:
        # Supavisor transaction mode does not support prepared statements.
        connect_args["statement_cache_size"] = 0
        connect_args["prepared_statement_cache_size"] = 0
    kwargs: dict[str, Any] = {"connect_args": connect_args, "pool_pre_ping": True}
    if for_worker:
        kwargs["poolclass"] = NullPool
    else:
        kwargs["pool_size"] = settings.database_pool_size
    return create_async_engine(settings.database_url.get_secret_value(), **kwargs)


class UnitOfWork:
    def __init__(self, conn: AsyncConnection, principal: Principal | None) -> None:
        self.conn = conn
        self.principal = principal
        self._in_user_role = False
        self._after_commit: list[AfterCommit] = []
        # Set by API-key authentication (Phase 9): requests from an API client have no user principal.
        self.api_client_id: Any | None = None

    def after_commit(self, callback: AfterCommit) -> None:
        """Run `callback` once the transaction has committed (e.g. enqueue a job)."""
        self._after_commit.append(callback)

    async def set_status_reason(self, reason: str | None) -> None:
        """Reason recorded by the booking status-history trigger for the next transition."""
        await self.execute("select set_config('app.status_reason', :r, true)", {"r": reason or ""})

    async def _enter_user_role(self) -> None:
        assert self.principal is not None
        await self.conn.execute(
            text("select set_config('request.jwt.claims', :claims, true)"),
            {"claims": json.dumps(self.principal.claims)},
        )
        await self.conn.execute(text("set local role authenticated"))
        self._in_user_role = True

    async def _leave_user_role(self) -> None:
        await self.conn.execute(text("reset role"))
        self._in_user_role = False

    async def execute(self, sql: str, params: Mapping[str, Any] | None = None) -> Result[Any]:
        return await self.conn.execute(text(sql), dict(params or {}))

    @asynccontextmanager
    async def system(self) -> AsyncIterator["UnitOfWork"]:
        """Temporarily run as the backend owner role (bypasses RLS)."""
        was_user = self._in_user_role
        if was_user:
            await self._leave_user_role()
        try:
            yield self
        finally:
            if was_user:
                await self._enter_user_role()

    async def has_permission(self, permission: str, scope_type: str = "platform",
                             scope_id: Any | None = None) -> bool:
        if self.principal is None:
            return False
        result = await self.execute(
            "select app.has_permission(:p, cast(:st as public.scope_type), cast(:sid as uuid))",
            {"p": permission, "st": scope_type, "sid": str(scope_id) if scope_id else None},
        )
        return bool(result.scalar())


class Database:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    @asynccontextmanager
    async def unit_of_work(self, principal: Principal | None) -> AsyncIterator[UnitOfWork]:
        async with self.engine.connect() as conn:
            async with conn.begin():
                uow = UnitOfWork(conn, principal)
                # Picked up by triggers (e.g. booking status history).
                await uow.execute(
                    "select set_config('app.actor_user_id', :uid, true), set_config('app.correlation_id', :cid, true)",
                    {"uid": str(principal.user_id) if principal else "",
                     "cid": get_request_info().correlation_id or ""},
                )
                if principal is not None:
                    # Claims are also set for system context so auth.uid() works in functions.
                    await uow._enter_user_role()
                yield uow
        # Committed. Failures here must not fail the request: background sweepers recover.
        for callback in uow._after_commit:
            try:
                await callback()
            except Exception:
                log.exception("after_commit_failed")

    async def dispose(self) -> None:
        await self.engine.dispose()


def get_database(request: Request) -> Database:
    return request.app.state.db


async def get_uow(
    request: Request,
    principal: OptionalPrincipal,
) -> AsyncIterator[UnitOfWork]:
    db: Database = request.app.state.db
    async with db.unit_of_work(principal) as uow:
        yield uow


Uow = Annotated[UnitOfWork, Depends(get_uow)]

__all__ = ["Database", "UnitOfWork", "Uow", "build_engine", "get_database", "get_settings"]
