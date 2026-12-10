import asyncio
from typing import Any

from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import build_engine
from app.core.logging import get_logger
from app.workers.celery_app import celery_app

log = get_logger(__name__)


def run_async(coro: Any) -> Any:
    return asyncio.run(coro)


@celery_app.task(name="system.ping")
def ping() -> str:
    return "pong"


@celery_app.task(name="maintenance.purge_idempotency_keys")
def purge_idempotency_keys() -> int:
    async def _purge() -> int:
        engine = build_engine(get_settings(), for_worker=True)
        try:
            async with engine.begin() as conn:
                result = await conn.execute(text("delete from public.idempotency_keys where expires_at < now()"))
                return result.rowcount or 0
        finally:
            await engine.dispose()

    deleted = run_async(_purge())
    log.info("idempotency_keys_purged", deleted=deleted)
    return deleted
