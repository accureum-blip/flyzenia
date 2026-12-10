"""Celery tasks: one per registered job, plus maintenance."""

import asyncio
from typing import Any

from sqlalchemy import text

from app.core.jobs import TransientJobError, registered_jobs, run_job
from app.core.logging import get_logger
from app.core.runtime import create_runtime
from app.workers.celery_app import celery_app

log = get_logger(__name__)
_loop: asyncio.AbstractEventLoop | None = None


def _run(coro: Any) -> Any:
    """One event loop + runtime per worker process (engines/Redis clients are loop-bound)."""
    global _loop
    if _loop is None:
        _loop = asyncio.new_event_loop()
        asyncio.set_event_loop(_loop)
        create_runtime(for_worker=True)
    return _loop.run_until_complete(coro)


def _make_task(name: str) -> None:
    @celery_app.task(name=name, bind=True, autoretry_for=(TransientJobError,), retry_backoff=5,
                     retry_backoff_max=300, retry_jitter=True, max_retries=8)
    def _task(self: Any, **payload: Any) -> Any:
        return _run(run_job(name, payload))


for _name in registered_jobs():
    _make_task(_name)


@celery_app.task(name="system.ping")
def ping() -> str:
    return "pong"


@celery_app.task(name="maintenance.purge_idempotency_keys")
def purge_idempotency_keys() -> int:
    async def _purge() -> int:
        from app.core.runtime import runtime

        async with runtime().db.engine.begin() as conn:
            result = await conn.execute(text("delete from public.idempotency_keys where expires_at < now()"))
            return result.rowcount or 0

    deleted = _run(_purge())
    log.info("idempotency_keys_purged", deleted=deleted)
    return deleted
