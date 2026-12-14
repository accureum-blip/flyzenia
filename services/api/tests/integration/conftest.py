"""Integration tests run against the local Supabase stack (`supabase start`) and Redis."""

import functools
import os
import subprocess
from collections.abc import AsyncIterator, Callable, Coroutine
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
from sqlalchemy.engine import make_url

from app.core.config import get_settings

REPO_ROOT = Path(__file__).resolve().parents[4]
PASSWORD = "Password123!"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _refuse_remote_targets() -> None:
    """These tests create and delete data. A developer's .env may point at a hosted project (staging or production);
    never run against one."""
    settings = get_settings()
    targets = {"DATABASE_URL": make_url(settings.database_url.get_secret_value()).host,
               "SUPABASE_URL": urlsplit(settings.supabase_url).hostname}
    remote = [name for name, host in targets.items() if host not in LOCAL_HOSTS]
    if remote:
        pytest.exit(f"Integration tests only run against the local Supabase stack; {', '.join(remote)} point elsewhere. "
                    "Unset them (or override them with the local values) to run the tests.", returncode=2)


_refuse_remote_targets()


@functools.cache
def _status() -> dict[str, str]:
    try:
        out = subprocess.run(["npx", "supabase", "status", "-o", "env"], cwd=REPO_ROOT,
                             capture_output=True, text=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    return {k: v.strip('"') for k, v in (line.split("=", 1) for line in out.splitlines() if "=" in line)}


def _publishable_key() -> str | None:
    key = os.environ.get("SUPABASE_PUBLISHABLE_KEY") or os.environ.get("SUPABASE_ANON_KEY")
    return key or _status().get("PUBLISHABLE_KEY") or _status().get("ANON_KEY")


# Partner invitations and documents need the secret key; take it from the local stack if unset.
if not os.environ.get("SUPABASE_SECRET_KEY") and get_settings().supabase_secret_key is None:
    secret = _status().get("SECRET_KEY")
    if secret:
        os.environ["SUPABASE_SECRET_KEY"] = secret
        get_settings.cache_clear()


@pytest.fixture(scope="session")
def publishable_key() -> str:
    settings = get_settings()
    try:
        httpx.get(f"{settings.supabase_url}/auth/v1/health", timeout=3)
    except httpx.HTTPError:
        pytest.skip("local Supabase is not running (run `pnpm db:start`)")
    key = _publishable_key()
    if not key:
        pytest.skip("could not determine Supabase publishable key")
    return key


@pytest.fixture(scope="session")
def sign_in(publishable_key: str) -> Callable[[str], str]:
    cache: dict[str, str] = {}

    def _sign_in(email: str) -> str:
        if email not in cache:
            res = httpx.post(
                f"{get_settings().supabase_url}/auth/v1/token?grant_type=password",
                headers={"apikey": publishable_key},
                json={"email": email, "password": PASSWORD},
                timeout=10,
            )
            res.raise_for_status()
            cache[email] = res.json()["access_token"]
        return cache[email]

    return _sign_in


@pytest.fixture(scope="session")
async def client(publishable_key: str) -> AsyncIterator[httpx.AsyncClient]:
    from app.main import create_app

    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


@pytest.fixture
def as_user(client: httpx.AsyncClient, sign_in: Callable[[str], str]):
    def _headers(email: str, **extra: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {sign_in(email)}", **extra}

    return _headers


Coro = Coroutine[Any, Any, Any]
