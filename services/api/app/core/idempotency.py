"""Idempotency for state-changing operations (blueprint §10, §14, §17).

Usage in a route:

    return await run_idempotent(uow, request, scope="POST /v1/x", payload=body, handler=do_it)

The key row is written in the request transaction. A concurrent duplicate
blocks on the primary key until the first request commits, then replays its
stored response. If the first request fails, its key row rolls back with it
and the client may retry with the same key.

Operations that call external systems (supplier booking, payment capture)
must instead commit the key row first and keep their own state machine; that
variant arrives with the booking module.
"""

import hashlib
import json
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.core.db import UnitOfWork
from app.core.errors import (
    IdempotencyInProgress,
    IdempotencyKeyMissing,
    IdempotencyKeyReused,
    Unauthenticated,
)

HEADER = "Idempotency-Key"


def request_hash(payload: Any) -> str:
    canonical = json.dumps(jsonable_encoder(payload), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


async def run_idempotent(
    uow: UnitOfWork,
    request: Request,
    *,
    scope: str,
    payload: Any,
    handler: Callable[[], Awaitable[tuple[int, Any]]],
) -> JSONResponse:
    if uow.principal is not None:
        owner = uow.principal.owner_key
    elif uow.api_client_id is not None:
        owner = f"api_client:{uow.api_client_id}"
    else:
        raise Unauthenticated()
    key = request.headers.get(HEADER)
    if not key or not (8 <= len(key) <= 255):
        raise IdempotencyKeyMissing()
    digest = request_hash(payload)

    async with uow.system():
        inserted = await uow.execute(
            """
            insert into public.idempotency_keys (owner, scope, key, request_hash)
            values (:owner, :scope, :key, :hash)
            on conflict do nothing
            returning key
            """,
            {"owner": owner, "scope": scope, "key": key, "hash": digest},
        )
        if inserted.first() is None:
            row = (
                await uow.execute(
                    """
                    select request_hash, state::text as state, response_status, response_body,
                           locked_until > now() as locked
                    from public.idempotency_keys
                    where owner = :owner and scope = :scope and key = :key
                    for update
                    """,
                    {"owner": owner, "scope": scope, "key": key},
                )
            ).one()
            if row.request_hash != digest:
                raise IdempotencyKeyReused()
            if row.state == "completed":
                return JSONResponse(row.response_body, status_code=row.response_status,
                                    headers={"Idempotent-Replayed": "true"})
            if row.locked:
                raise IdempotencyInProgress()
            await uow.execute(
                "update public.idempotency_keys set locked_until = now() + interval '2 minutes' "
                "where owner = :owner and scope = :scope and key = :key",
                {"owner": owner, "scope": scope, "key": key},
            )

    status_code, body = await handler()
    encoded = jsonable_encoder(body)

    async with uow.system():
        await uow.execute(
            """
            update public.idempotency_keys
               set state = 'completed', response_status = :status,
                   response_body = cast(:body as jsonb), completed_at = now()
             where owner = :owner and scope = :scope and key = :key
            """,
            {"status": status_code, "body": json.dumps(encoded), "owner": owner, "scope": scope, "key": key},
        )
    return JSONResponse(encoded, status_code=status_code)
