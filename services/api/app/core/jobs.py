"""Background jobs.

Handlers are plain async functions registered by name. They are enqueued with
`enqueue(uow, name, **payload)`, which dispatches only after the surrounding
transaction commits, so a worker never sees uncommitted state.

* JOBS_MODE=celery: dispatched to Celery (app.workers.tasks wraps every handler).
* JOBS_MODE=inline: awaited in-process right after commit (tests, local without workers).

Handlers must be idempotent and re-entrant: they can be retried, and sweepers
re-enqueue work that looks stuck.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.core.db import UnitOfWork
from app.core.logging import get_logger

log = get_logger(__name__)
JobHandler = Callable[..., Awaitable[Any]]
_registry: dict[str, JobHandler] = {}


class TransientJobError(Exception):
    """Raise from a handler to have the job retried with backoff."""


def job(name: str) -> Callable[[JobHandler], JobHandler]:
    def register(fn: JobHandler) -> JobHandler:
        if name in _registry and _registry[name] is not fn:
            raise RuntimeError(f"duplicate job name {name}")
        _registry[name] = fn
        return fn

    return register


def registered_jobs() -> dict[str, JobHandler]:
    import app.jobs  # noqa: F401  (imports every module that registers jobs)

    return dict(_registry)


async def run_job(name: str, payload: dict[str, Any]) -> Any:
    handler = registered_jobs()[name]
    log.info("job_start", job=name)
    result = await handler(**payload)
    log.info("job_done", job=name)
    return result


async def dispatch(name: str, payload: dict[str, Any]) -> None:
    if get_settings().jobs_mode == "inline":
        try:
            await run_job(name, payload)
        except Exception:
            log.exception("inline_job_failed", job=name)
        return
    from app.workers.celery_app import celery_app

    await run_in_threadpool(celery_app.send_task, name, kwargs=payload)


def enqueue(uow: UnitOfWork, name: str, **payload: Any) -> None:
    async def _send() -> None:
        await dispatch(name, payload)

    uow.after_commit(_send)
