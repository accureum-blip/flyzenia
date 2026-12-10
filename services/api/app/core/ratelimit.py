"""Fixed-window rate limits in Redis, for anonymous endpoints."""

from app.core.errors import TooManyRequests
from app.core.runtime import runtime


async def enforce(bucket: str, identity: str, *, limit: int, window_seconds: int) -> None:
    key = f"ratelimit:{bucket}:{identity}"
    redis = runtime().redis
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, window_seconds)
    if count > limit:
        raise TooManyRequests("Please try again later")
