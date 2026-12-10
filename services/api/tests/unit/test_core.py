from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.auth import principal_from_claims
from app.core.errors import Forbidden, Unauthenticated, install_error_handlers
from app.core.idempotency import request_hash
from app.core.logging import REDACTED, redact
from app.core.middleware import RequestContextMiddleware
from app.modules.admin.schemas import RoleAssignmentCreate


def test_redact_nested_sensitive_keys():
    data = {"email": "a@b.c", "password": "x", "nested": [{"api_key": "k", "ok": 1}], "Authorization": "Bearer t"}
    assert redact(data) == {"email": "a@b.c", "password": REDACTED,
                            "nested": [{"api_key": REDACTED, "ok": 1}], "Authorization": REDACTED}


def test_redact_does_not_hit_innocent_keys():
    data = {"company": "Acme", "expanded": True, "pan": "4111", "card_number": "4111", "passenger_count": 2}
    assert redact(data) == {"company": "Acme", "expanded": True, "pan": REDACTED, "card_number": REDACTED,
                            "passenger_count": 2}


def test_request_hash_is_order_independent():
    assert request_hash({"a": 1, "b": [1, 2]}) == request_hash({"b": [1, 2], "a": 1})
    assert request_hash({"a": 1}) != request_hash({"a": 2})


def test_principal_requires_user_session():
    with pytest.raises(Unauthenticated):
        principal_from_claims({"sub": str(uuid4()), "role": "anon"})
    with pytest.raises(Unauthenticated):
        principal_from_claims({"sub": str(uuid4()), "role": "authenticated", "account_status": "suspended"})
    p = principal_from_claims({"sub": str(uuid4()), "role": "authenticated", "actor_type": "platform_staff"})
    assert p.is_platform_staff and p.owner_key.startswith("user:")


def test_role_assignment_scope_validation():
    with pytest.raises(ValueError):
        RoleAssignmentCreate(user_id=uuid4(), role_code="super_admin", scope_type="platform", scope_id=uuid4())
    with pytest.raises(ValueError):
        RoleAssignmentCreate(user_id=uuid4(), role_code="tenant_admin", scope_type="tenant")


def test_errors_are_problem_json_with_correlation_id():
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)

    @app.get("/boom")
    async def boom():
        raise Forbidden("nope")

    res = TestClient(app).get("/boom", headers={"x-correlation-id": "test-corr-123"})
    assert res.status_code == 403
    assert res.headers["content-type"] == "application/problem+json"
    assert res.json()["code"] == "forbidden"
    assert res.json()["correlation_id"] == "test-corr-123"
    assert res.headers["x-correlation-id"] == "test-corr-123"
