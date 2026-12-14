"""The website's Contact page opens a support request with that brand; signed-in shoppers' trip list carries the
PNR, trip end, traveller count and whether a receipt exists. Seed: Demo Travel Brand on demo.localhost."""

import uuid

import pytest
from sqlalchemy import text

from app.core.runtime import runtime

pytestmark = pytest.mark.integration
DEMO = "00000000-0000-0000-0000-0000000000b1"
STOREFRONT = {"X-Storefront-Host": "demo.localhost"}


async def test_contact_form_opens_a_request_for_the_brand(client):
    email = f"visitor-{uuid.uuid4().hex[:6]}@example.com"
    body = {"name": "Vera  Visitor", "email": email, "subject": "Group booking",
            "category": "other", "message": "We are twelve people flying to Dubai in May."}
    assert (await client.post("/v1/support/contact", json=body)).status_code == 422
    res = await client.post("/v1/support/contact", json=body, headers=STOREFRONT)
    assert res.status_code == 201, res.json()
    ref = res.json()["reference"]
    async with runtime().db.engine.connect() as conn:
        t = (await conn.execute(text(
            """select t.tenant_id, t.requester_name, t.requester_user_id, t.status::text as status,
                      (select count(*) from public.support_messages m where m.ticket_id = t.id) as messages,
                      (select count(*) from public.notifications_outbox o
                        where o.template = 'support_ticket_created' and o.recipient = :e) as emails
               from public.support_tickets t where t.reference = :r"""), {"r": ref, "e": email})).one()
    assert str(t.tenant_id) == DEMO and t.requester_name == "Vera Visitor" and t.requester_user_id is None
    assert t.status == "open" and t.messages == 1 and t.emails == 1

    # A booking reference that does not belong to this email is not attached.
    res = await client.post("/v1/support/contact", headers=STOREFRONT,
                            json=body | {"booking_reference": "ZZZZZZ", "subject": "My booking"})
    assert res.status_code == 201
    async with runtime().db.engine.connect() as conn:
        booking = (await conn.execute(text("select booking_id from public.support_tickets where reference = :r"),
                                      {"r": res.json()["reference"]})).scalar()
    assert booking is None

    unknown = await client.post("/v1/support/contact", json=body, headers={"X-Storefront-Host": "nope.localhost"})
    assert unknown.status_code == 404
