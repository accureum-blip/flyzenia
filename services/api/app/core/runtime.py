"""Process-wide resources (DB, Redis), created by the API lifespan or a worker process."""

from dataclasses import dataclass

from redis.asyncio import Redis

from app.core.config import Settings, get_settings
from app.core.db import Database, build_engine


@dataclass
class Runtime:
    settings: Settings
    db: Database
    redis: Redis

    async def close(self) -> None:
        await self.db.dispose()
        await self.redis.aclose()


_runtime: Runtime | None = None


def create_runtime(*, for_worker: bool = False) -> Runtime:
    global _runtime
    settings = get_settings()
    _runtime = Runtime(
        settings=settings,
        db=Database(build_engine(settings, for_worker=for_worker)),
        redis=Redis.from_url(settings.redis_url, decode_responses=True),
    )
    return _runtime


def runtime() -> Runtime:
    if _runtime is None:
        raise RuntimeError("runtime not initialised")
    return _runtime
