"""The signed-in user's own account page: profile, password, roles and recent changes."""

import uuid

import httpx
import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.core.runtime import runtime

pytestmark = pytest.mark.integration

ADMIN = "admin@flyzenia.local"
OWNER = "owner@skyline.local"
PASSWORD = "Password123!"


def _admin_headers() -> dict[str, str]:
    key = get_settings().supabase_secret_key
    assert key is not None, "SUPABASE_SECRET_KEY is needed for this test"
    return {"apikey": key.get_secret_value(), "Authorization": f"Bearer {key.get_secret_value()}"}


def _token(email: str, password: str, publishable_key: str) -> int:
    return httpx.post(f"{get_settings().supabase_url}/auth/v1/token?grant_type=password",
                      headers={"apikey": publishable_key}, json={"email": email, "password": password},
                      timeout=10).status_code


@pytest.fixture
async def shopper():
    """A throwaway customer account, so no seeded password is ever changed."""
    email = f"acct-{uuid.uuid4().hex[:8]}@account-test.example.com"
    async with httpx.AsyncClient(timeout=10) as http:
        res = await http.post(f"{get_settings().supabase_url}/auth/v1/admin/users", headers=_admin_headers(),
                              json={"email": email, "password": PASSWORD, "email_confirm": True,
                                    "user_metadata": {"full_name": "Account Tester"}})
    res.raise_for_status()
    yield email
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("delete from auth.users where email = :e"), {"e": email})


async def test_account_overview(client, as_user):
    res = await client.get("/v1/me/account", headers=as_user(OWNER))
    assert res.status_code == 200, res.json()
    a = res.json()
    assert a["email"] == OWNER and a["partner_name"] and a["last_sign_in_at"]
    owner = next(r for r in a["roles"] if r["role_name"] == "Partner Owner")
    assert owner["scope_type"] == "partner" and owner["scope_label"] == a["partner_name"]
    assert "bookings.create" in owner["permissions"]

    admin = (await client.get("/v1/me/account", headers=as_user(ADMIN))).json()
    assert [(r["role_name"], r["scope_label"]) for r in admin["roles"]] == [("Super Admin", "Platform")]
    assert all(c["action"] for c in admin["recent_changes"])
    assert (await client.get("/v1/me/account")).status_code == 401


async def test_profile_and_password(client, as_user, shopper, publishable_key):
    me = as_user(shopper)
    res = await client.patch("/v1/me", headers=me, json={"full_name": "  Account   Tester-Two ", "phone": "+44 20 7946 0000"})
    assert res.status_code == 200, res.json()
    assert (res.json()["full_name"], res.json()["phone"]) == ("Account Tester-Two", "+44 20 7946 0000")
    assert (await client.patch("/v1/me", headers=me, json={"full_name": "X"})).status_code == 422
    assert (await client.patch("/v1/me", headers=me, json={"full_name": "Valid", "phone": "call me"})).status_code == 422

    new = "Better-pass-2027"
    res = await client.post("/v1/me/password", headers=me, json={"current_password": "wrong-one-1", "new_password": new})
    assert res.status_code == 422 and res.json()["code"] == "wrong_password"
    res = await client.post("/v1/me/password", headers=me, json={"current_password": PASSWORD, "new_password": "short1"})
    assert res.status_code == 422
    res = await client.post("/v1/me/password", headers=me,
                            json={"current_password": PASSWORD, "new_password": "onlyletterslong"})
    assert res.status_code == 422
    res = await client.post("/v1/me/password", headers=me, json={"current_password": PASSWORD, "new_password": new})
    assert res.status_code == 204, res.text

    assert _token(shopper, new, publishable_key) == 200
    assert _token(shopper, PASSWORD, publishable_key) == 400
    account = (await client.get("/v1/me/account", headers=me)).json()
    assert account["password_changed_at"]
    assert [c["action"] for c in account["recent_changes"]][:2] == ["user.password_changed", "user.profile_updated"]
    async with runtime().db.engine.connect() as conn:
        sent = (await conn.execute(text(
            "select count(*) from public.notifications_outbox where template = 'password_changed' and recipient = :e"),
            {"e": shopper})).scalar()
    assert sent == 1

    # Too many attempts are refused for a while.
    for _ in range(4):
        await client.post("/v1/me/password", headers=me, json={"current_password": "nope-nope-1", "new_password": new})
    res = await client.post("/v1/me/password", headers=me, json={"current_password": new, "new_password": "Another-2028"})
    assert res.status_code == 429
