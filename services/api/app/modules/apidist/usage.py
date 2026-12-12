"""Usage metering for API clients.

Counters live in Redis (one hash per client and UTC day) so metering never adds a database write to each request.
The `apidist.flush_usage` job copies them into `api_usage_daily` every few minutes; reads and billing flush first.
Copies are absolute and never decrease a stored count, so flushing twice (or after Redis lost data) is safe.
When a day's counter is created (the first request of the day, or the first after Redis lost data) it is seeded
from what was already flushed, so at most the requests since the last flush (about a minute) can be lost.
"""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import text

from app.core.db import UnitOfWork
from app.core.jobs import job
from app.core.logging import get_logger
from app.core.runtime import runtime
from app.modules.apidist.schemas import UsageDay

log = get_logger(__name__)
FIELDS = ("requests", "searches", "bookings", "rejected")
DIRTY = "apiusage:dirty"
KEEP_SECONDS = 40 * 86400
SEEDED = "_seeded"


def _key(client_id: UUID | str, day: date) -> str:
    return f"apiusage:{client_id}:{day.isoformat()}"


def utc_today() -> date:
    return datetime.now(UTC).date()


async def count(client_id: UUID, field: str, n: int = 1) -> int:
    """Add to today's counter; returns the new value."""
    assert field in FIELDS
    redis = runtime().redis
    day = utc_today()
    key = _key(client_id, day)
    async with redis.pipeline(transaction=True) as pipe:
        pipe.hincrby(key, field, n)
        pipe.hsetnx(key, SEEDED, 1)
        pipe.expire(key, KEEP_SECONDS)
        pipe.sadd(DIRTY, f"{client_id}:{day.isoformat()}")
        value, first, _, _ = await pipe.execute()
    if first:
        value = int(value) + await _seed(client_id, day, key, field)
    return int(value)


async def _seed(client_id: UUID, day: date, key: str, field: str) -> int:
    """Add the already-flushed counts to a freshly created counter. Returns what was added to `field`."""
    async with runtime().db.engine.connect() as conn:
        row = (await conn.execute(text(
            "select requests, searches, bookings, rejected from public.api_usage_daily "
            "where api_client_id = :c and day = :d"), {"c": client_id, "d": day})).first()
    if row is None:
        return 0
    stored = dict(row._mapping)
    if any(stored.values()):
        async with runtime().redis.pipeline(transaction=True) as pipe:
            for f in FIELDS:
                if stored[f]:
                    pipe.hincrby(key, f, int(stored[f]))
            await pipe.execute()
        log.warning("api_usage_reseeded", client_id=str(client_id), day=day.isoformat())
    return int(stored[field] or 0)


async def today(client_id: UUID) -> UsageDay:
    raw = await runtime().redis.hgetall(_key(client_id, utc_today()))
    values = {(k.decode() if isinstance(k, bytes) else k): int(v) for k, v in raw.items()}
    return UsageDay(day=utc_today(), **{f: values.get(f, 0) for f in FIELDS})


async def flush(uow: UnitOfWork, client_id: UUID | None = None) -> int:
    """Copy Redis counters into api_usage_daily (all clients, or one). Returns the rows written."""
    redis = runtime().redis
    members = [m.decode() if isinstance(m, bytes) else m for m in await redis.smembers(DIRTY)]
    if client_id is not None:
        members = [m for m in members if m.startswith(f"{client_id}:")]
    written = 0
    async with uow.system():
        for member in members:
            cid, day = member.rsplit(":", 1)
            raw = await redis.hgetall(_key(cid, date.fromisoformat(day)))
            values = {(k.decode() if isinstance(k, bytes) else k): int(v) for k, v in raw.items()}
            exists = (await uow.execute("select 1 from public.api_clients where id = :c", {"c": cid})).first()
            if exists:
                await uow.execute(
                    """insert into public.api_usage_daily (api_client_id, day, requests, searches, bookings, rejected)
                       values (:c, :d, :requests, :searches, :bookings, :rejected)
                       on conflict (api_client_id, day) do update set
                         requests = greatest(api_usage_daily.requests, excluded.requests),
                         searches = greatest(api_usage_daily.searches, excluded.searches),
                         bookings = greatest(api_usage_daily.bookings, excluded.bookings),
                         rejected = greatest(api_usage_daily.rejected, excluded.rejected),
                         updated_at = now()""",
                    {"c": cid, "d": date.fromisoformat(day), **{f: values.get(f, 0) for f in FIELDS}})
                written += 1
            # Past days are final once copied; today's member stays until tomorrow.
            if date.fromisoformat(day) < utc_today():
                await redis.srem(DIRTY, member)
    return written


@job("apidist.flush_usage")
async def flush_usage() -> str:
    async with runtime().db.unit_of_work(None) as uow:
        n = await flush(uow)
    return f"{n} rows"


async def history(uow: UnitOfWork, client_id: UUID, days: int = 31) -> list[UsageDay]:
    """Daily usage, newest first, flushed so today is current."""
    await flush(uow, client_id)
    since = utc_today() - timedelta(days=days - 1)
    async with uow.system():
        rows = (await uow.execute(
            """select day, requests, searches, bookings, rejected from public.api_usage_daily
               where api_client_id = :c and day >= :s order by day desc""", {"c": client_id, "s": since})).all()
    return [UsageDay(**r._mapping) for r in rows]
