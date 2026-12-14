"""Multiple API connections: adding and configuring connections, encrypted credentials, provider attribution."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app.core.crypto import decrypt_json
from app.core.runtime import runtime

pytestmark = pytest.mark.integration

ADMIN = "admin@flyzenia.local"
AGENT = "agent@skyline.local"
BRAND_ADMIN = "brandadmin@demo.local"
DEPART = (datetime.now(UTC).date() + timedelta(days=45)).isoformat()
SEARCH = {"origin": "LHR", "destination": "JFK", "departure_date": DEPART, "adults": 1}


async def _cleanup(code: str) -> None:
    async with runtime().db.engine.begin() as conn:
        await conn.execute(text("delete from public.flight_api_providers where code = :c"), {"c": code})


async def _credentials(provider_id: str) -> dict:
    async with runtime().db.engine.connect() as conn:
        row = (await conn.execute(text(
            "select secret_ciphertext from public.provider_credentials where provider_id = :p"),
            {"p": provider_id})).one()
    assert "s3cret" not in row.secret_ciphertext
    return decrypt_json(row.secret_ciphertext)


async def test_adapter_catalogue(client, as_user):
    res = await client.get("/v1/admin/providers/adapters", headers=as_user(ADMIN))
    assert res.status_code == 200
    xa = next(a for a in res.json() if a["key"] == "xml_agency")
    keys = {f["key"]: f for f in xa["fields"]}
    assert keys["api_password"]["kind"] == "secret" and keys["api_login"]["required"]
    assert xa["test_defaults"]["base_url"].startswith("http://test-api.xml.agency")


async def test_add_configure_and_rotate_connection(client, as_user):
    admin = as_user(ADMIN)
    code = f"xa_{uuid.uuid4().hex[:8]}"
    body = {"code": code, "name": "XML.Agency (it)", "adapter": "xml_agency", "environment": "test",
            "values": {"base_url": "http://test-api.xml.agency/SiteCity", "api_login": "agency1",
                       "api_password": "s3cret-one", "device_id": "dev1", "currency": "EUR", "language": "EN"}}
    try:
        missing = await client.post("/v1/admin/providers", headers=admin,
                                    json={**body, "values": {**body["values"], "api_login": ""}})
        assert missing.status_code == 422 and "API login" in missing.text

        res = await client.post("/v1/admin/providers", headers=admin, json=body)
        assert res.status_code == 201, res.json()
        p = res.json()
        assert "s3cret" not in res.text                                   # secrets are never returned
        assert p["secrets_set"] == ["api_password"] and p["connection"]["api_login"] == "agency1"
        assert p["is_enabled"] is False and p["settings"] == [] and p["adapter_name"].startswith("XML.Agency")
        assert await _credentials(p["id"]) == {"api_password": "s3cret-one"}

        dup = await client.post("/v1/admin/providers", headers=admin, json=body)
        assert dup.status_code == 409

        # change a setting without re-entering the password; then rotate the password
        res = await client.put(f"/v1/admin/providers/{p['id']}/connection", headers=admin,
                               json={"values": {"api_login": "agency2", "api_password": ""}})
        assert res.status_code == 200 and res.json()["connection"]["api_login"] == "agency2"
        assert await _credentials(p["id"]) == {"api_password": "s3cret-one"}
        res = await client.put(f"/v1/admin/providers/{p['id']}/connection", headers=admin,
                               json={"values": {"api_password": "s3cret-two", "token_guid": "abc"}})
        assert sorted(res.json()["secrets_set"]) == ["api_password", "token_guid"]
        assert await _credentials(p["id"]) == {"api_password": "s3cret-two", "token_guid": "abc"}

        bad = await client.put(f"/v1/admin/providers/{p['id']}/connection", headers=admin,
                               json={"values": {"currency": "XXX"}})
        assert bad.status_code == 422

        logs = (await client.get("/v1/admin/audit-logs?resource_type=flight_api_provider", headers=admin)).json()
        assert "s3cret" not in json.dumps(logs)
    finally:
        await _cleanup(code)


async def test_only_supplier_managers_add_connections(client, as_user):
    res = await client.post("/v1/admin/providers", headers=as_user(BRAND_ADMIN), json={
        "code": "xa_nope", "name": "Nope", "adapter": "xml_agency", "values": {}})
    assert res.status_code == 403


async def test_search_attribution_is_internal(client, as_user):
    shopper = (await client.post("/v1/flights/search", json=SEARCH, headers={"X-Storefront-Host": "localhost"})).json()
    assert shopper["providers"] is None and all(o["source"] is None for o in shopper["offers"])

    agent = (await client.post("/v1/flights/search", json=SEARCH, headers=as_user(AGENT))).json()
    assert agent["offers"] and all(o["source"] == {"code": "mock", "name": "Mock Flights (dev)"}
                                   for o in agent["offers"])
    [summary] = agent["providers"]
    assert summary["code"] == "mock" and summary["offers"] == 6 and summary["shown"] == 6
    assert summary["error"] is None

    offer = await client.get(f"/v1/flights/offers/{agent['offers'][0]['id']}", headers=as_user(AGENT))
    assert offer.json()["source"]["code"] == "mock"


async def test_hotelbeds_connection_is_a_hotel_supplier(client, as_user):
    admin = as_user(ADMIN)
    hb = next(a for a in (await client.get("/v1/admin/providers/adapters", headers=admin)).json()
              if a["key"] == "hotelbeds")
    assert hb["product"] == "hotel" and {f["key"] for f in hb["fields"] if f["kind"] == "secret"} == {"api_key", "secret"}
    code = f"hb_{uuid.uuid4().hex[:8]}"
    try:
        res = await client.post("/v1/admin/providers", headers=admin, json={
            "code": code, "name": "Hotelbeds (it)", "adapter": "hotelbeds", "environment": "test",
            "values": {"base_url": "https://api.test.hotelbeds.com", "api_key": "k-123456", "secret": "s-abcdef"}})
        assert res.status_code == 201, res.json()
        assert res.json()["product"] == "hotel" and "s-abcdef" not in res.text
        assert sorted(res.json()["secrets_set"]) == ["api_key", "secret"]
    finally:
        await _cleanup(code)
