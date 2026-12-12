"""Privileged Supabase calls with the secret key: GoTrue admin (invitations) and Storage.

The secret key never leaves the backend. Supabase sends no email for these calls:
we create the user and a one-time token, then send our own branded email.
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import get_logger

log = get_logger(__name__)


class ServiceUnavailable(AppError):
    status_code, code, title = 503, "service_unavailable", "A dependent service is unavailable"


@dataclass(frozen=True, slots=True)
class InviteLink:
    user_id: UUID
    hashed_token: str
    verification_type: str  # "invite" for new users, "magiclink" for confirmed ones


def _headers(json_body: bool = True) -> dict[str, str]:
    key = get_settings().supabase_secret_key
    if key is None:
        raise ServiceUnavailable("SUPABASE_SECRET_KEY is not configured")
    h = {"apikey": key.get_secret_value(), "Authorization": f"Bearer {key.get_secret_value()}"}
    if json_body:
        h["Content-Type"] = "application/json"
    return h


def _url(path: str) -> str:
    return f"{get_settings().supabase_url.rstrip('/')}{path}"


async def _post(path: str, *, json: Any = None, content: bytes | None = None,
                headers: dict[str, str] | None = None) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            return await client.post(_url(path), json=json, content=content,
                                     headers=headers or _headers())
    except httpx.HTTPError as exc:
        log.warning("supabase_admin_unreachable", path=path, error=str(exc))
        raise ServiceUnavailable("Supabase is unreachable") from exc


async def generate_invite_link(email: str, *, full_name: str | None) -> InviteLink:
    """Create (or re-use an unconfirmed) auth user and return a one-time token for them."""
    data = {"full_name": full_name} if full_name else {}
    res = await _post("/auth/v1/admin/generate_link", json={"type": "invite", "email": email, "data": data})
    if res.status_code == 422:
        # Already confirmed (e.g. accepted earlier): fall back to a sign-in link.
        res = await _post("/auth/v1/admin/generate_link", json={"type": "magiclink", "email": email})
    if res.status_code >= 400:
        log.warning("generate_link_failed", status=res.status_code, body=res.text[:300])
        raise ServiceUnavailable("Could not create the invitation")
    body = res.json()
    return InviteLink(user_id=UUID(body["id"]), hashed_token=body["hashed_token"],
                      verification_type=body.get("verification_type", "invite"))


async def storage_upload(bucket: str, path: str, data: bytes, content_type: str) -> None:
    headers = _headers(json_body=False) | {"Content-Type": content_type, "x-upsert": "false"}
    res = await _post(f"/storage/v1/object/{bucket}/{quote(path)}", content=data, headers=headers)
    if res.status_code >= 400:
        log.warning("storage_upload_failed", status=res.status_code, body=res.text[:300])
        raise ServiceUnavailable("Could not store the file")


async def storage_delete(bucket: str, path: str) -> None:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            await client.request("DELETE", _url(f"/storage/v1/object/{bucket}"),
                                 json={"prefixes": [path]}, headers=_headers())
    except httpx.HTTPError:
        log.warning("storage_delete_failed", path=path)


async def storage_signed_url(bucket: str, path: str, *, expires_in: int = 300, download_name: str | None = None) -> str:
    res = await _post(f"/storage/v1/object/sign/{bucket}/{quote(path)}", json={"expiresIn": expires_in})
    if res.status_code >= 400:
        raise ServiceUnavailable("Could not create a download link")
    url = _url(f"/storage/v1{res.json()['signedURL']}")
    if download_name:
        url += f"&download={quote(download_name)}"
    return url


async def verify_password(email: str, password: str) -> bool:
    """Check a user's current password with a password grant, then end the session that the check created."""
    res = await _post("/auth/v1/token?grant_type=password", json={"email": email, "password": password})
    if res.status_code >= 500:
        log.warning("password_check_failed", status=res.status_code)
        raise ServiceUnavailable("Could not check the password")
    if res.status_code != 200:
        return False
    token = res.json().get("access_token")
    if token:
        headers = _headers() | {"Authorization": f"Bearer {token}"}
        try:
            await _post("/auth/v1/logout?scope=local", headers=headers)
        except ServiceUnavailable:
            log.warning("password_check_logout_failed")
    return True


async def set_password(user_id: UUID, password: str) -> None:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            res = await client.put(_url(f"/auth/v1/admin/users/{user_id}"), json={"password": password},
                                   headers=_headers())
    except httpx.HTTPError as exc:
        raise ServiceUnavailable("Supabase is unreachable") from exc
    if res.status_code == 422:
        raise PasswordRejected(res.json().get("msg") or "The new password was rejected")
    if res.status_code >= 400:
        log.warning("set_password_failed", status=res.status_code, body=res.text[:300])
        raise ServiceUnavailable("Could not change the password")


class PasswordRejected(AppError):
    status_code, code, title = 422, "weak_password", "The new password was rejected"
