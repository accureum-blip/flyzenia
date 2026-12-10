"""Integration tests run against the local Supabase stack (`supabase start`) and Redis."""

import os
import subprocess
from collections.abc import AsyncIterator, Callable, Coroutine
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.core.config import get_settings

REPO_ROOT = Path(__file__).resolve().parents[4]
PASSWORD = "Password123!"


def _publishable_key() -> str | None:
    key = os.environ.get("SUPABASE_PUBLISHABLE_KEY") or os.environ.get("SUPABASE_ANON_KEY")
    if key:
        return key
    try:
        out = subprocess.run(["npx", "supabase", "status", "-o", "env"], cwd=REPO_ROOT,
                             capture_output=True, text=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    values = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    key = values.get("PUBLISHABLE_KEY") or values.get("ANON_KEY")
    return key.strip('"') if key else None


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
