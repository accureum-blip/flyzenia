"""Airline schedule changes (suppliers that report them: Duffel, and the mock supplier in development).

A supplier webhook names an order; the change is matched to our booking by the order id in supplier_meta or the
supplier reference, stored once per supplier change id, and the customer is emailed. The customer (or staff with
bookings.amend) accepts it - the supplier is told, and the booking's itinerary is re-read from the supplier - or
cancels the booking through the normal cancellation flow."""

from collections.abc import Mapping
from typing import Any, cast
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound
from app.core.logging import get_logger
from app.core.runtime import runtime
from app.modules.notifications.service import queue_email
from app.modules.provider_routing.service import ProviderConfig, call_provider, provider_by_code
from app.suppliers.base import (
    Journey,
    ScheduleChange,
    ScheduleChangeProvider,
    SupplierEvent,
    SupplierRejected,
    SupplierUnavailable,
)

log = get_logger(__name__)
LIVE = ("confirmed", "ticketed")


def journey_json(j: Journey) -> dict[str, Any]:
    return {"origin": j.origin, "destination": j.destination, "departure_at": j.departure_at.isoformat(),
            "arrival_at": j.arrival_at.isoformat(), "duration_minutes": j.duration_minutes,
            "segments": [{**s.__dict__, "departure_at": s.departure_at.isoformat(),
                          "arrival_at": s.arrival_at.isoformat()} for s in j.segments]}


def _describe(journeys: list[dict[str, Any]]) -> str:
    return "; ".join(f"{j['origin']}→{j['destination']} {', '.join(s['flight_number'] for s in j['segments'])} "
                     f"departing {j['departure_at'][:16].replace('T', ' ')}, arriving "
                     f"{j['arrival_at'][:16].replace('T', ' ')}" for j in journeys) or "—"


async def booking_for_order(uow: UnitOfWork, provider_code: str, order_ref: str) -> Any:
    async with uow.system():
        return (await uow.execute(
            """select id, reference, tenant_id, status::text as status, contact_email::text as contact_email,
                      provider_code, supplier_reference, supplier_meta
               from public.bookings
               where provider_code = :c and (supplier_meta ->> 'order_id' = :r or supplier_reference = :r)
               order by created_at desc limit 1""", {"c": provider_code, "r": order_ref})).first()


async def record_change(uow: UnitOfWork, config: ProviderConfig, booking: Any, change: ScheduleChange) -> bool:
    """Store or update one change; emails the customer the first time a pending change is seen. True if new."""
    import json

    removed = [journey_json(j) for j in change.removed]
    added = [journey_json(j) for j in change.added]
    async with uow.system():
        row = (await uow.execute(
            """insert into public.booking_schedule_changes
                 (booking_id, provider_id, supplier_change_id, status, removed, added, available_actions, resolved_at)
               values (:b, :p, :c, :s, cast(:removed as jsonb), cast(:added as jsonb), :actions,
                       case when :s = 'pending' then null else now() end)
               on conflict (provider_id, supplier_change_id) do update
                 set status = case when booking_schedule_changes.status = 'pending' then excluded.status
                                   else booking_schedule_changes.status end,
                     available_actions = excluded.available_actions,
                     resolved_at = case when booking_schedule_changes.status = 'pending'
                                         and excluded.status <> 'pending' then now()
                                        else booking_schedule_changes.resolved_at end
               returning id, (xmax = 0) as inserted, status""",
            {"b": booking.id, "p": config.id, "c": change.id, "s": change.status, "removed": json.dumps(removed),
             "added": json.dumps(added), "actions": change.actions})).first()
        assert row is not None
        if row.inserted and row.status == "pending" and booking.status in LIVE:
            lead = (await uow.execute(
                "select given_name from public.booking_passengers where booking_id = :b order by sequence limit 1",
                {"b": booking.id})).scalar()
            await queue_email(uow, tenant_id=booking.tenant_id, template="schedule_change",
                              recipient=booking.contact_email, dedupe_key=f"schedule_change:{row.id}",
                              payload={"reference": booking.reference, "name": lead or "traveller",
                                       "was": _describe(removed), "now": _describe(added)})
            await uow.execute("update public.booking_schedule_changes set customer_notified_at = now() where id = :id",
                              {"id": row.id})
    if row.inserted:
        await audit.record(uow, action="booking.schedule_change_detected", resource_type="booking",
                           resource_id=booking.id, tenant_id=booking.tenant_id, actor_type="system",
                           after={"supplier_change_id": change.id[:100], "status": change.status,
                                  "removed": removed, "added": added})
    return bool(row.inserted)


async def _changes_for(config: ProviderConfig, order_ref: str, meta: Mapping[str, Any] | None) -> list[ScheduleChange]:
    rt = runtime()
    return await call_provider(rt.db, rt.redis, config, "schedule_changes", lambda prov: cast(
        ScheduleChangeProvider, prov).schedule_changes(order_ref, meta))


async def handle_event(uow: UnitOfWork, config: ProviderConfig, event: SupplierEvent) -> str | None:
    """None when acted on, else why the event was ignored."""
    if event.type.startswith("ping"):
        return "ping"
    order_ref = event.change.order_ref if event.change else event.order_ref
    if not order_ref:
        return "event type not handled"
    booking = await booking_for_order(uow, config.code, order_ref)
    if booking is None:
        return "no booking for this order"
    changes = [event.change] if event.change else await _changes_for(config, order_ref, booking.supplier_meta)
    if not changes:
        return "no schedule changes on this order"
    for change in changes:
        await record_change(uow, config, booking, change)
    return None


async def sync_booking(uow: UnitOfWork, booking_id: UUID) -> int:
    """Re-read a booking's changes from the supplier (staff); returns how many were new."""
    async with uow.system():
        b = (await uow.execute(
            """select id, reference, tenant_id, status::text as status, contact_email::text as contact_email,
                      provider_code, supplier_reference, supplier_meta
               from public.bookings where id = :id""", {"id": booking_id})).first()
    if b is None or not b.supplier_reference:
        raise NotFound("Booking not found or not yet held by a supplier")
    config = await provider_by_code(uow, b.provider_code)
    if config is None:
        raise Conflict("The booking's supplier connection no longer exists")
    order_ref = str((b.supplier_meta or {}).get("order_id") or b.supplier_reference)
    try:
        changes = await _changes_for(config, order_ref, b.supplier_meta)
    except AttributeError as exc:
        raise Conflict("This supplier does not report schedule changes") from exc
    except (SupplierRejected, SupplierUnavailable) as exc:
        raise Conflict(f"Supplier error: {exc}") from exc
    return sum([await record_change(uow, config, b, c) for c in changes])


async def accept_change(uow: UnitOfWork, booking_id: UUID, change_id: UUID) -> None:
    from app.modules.bookings.service import _require_actor, lock_booking

    b = await lock_booking(uow, booking_id)
    await _require_actor(uow, b, "bookings.amend")
    async with uow.system():
        row = (await uow.execute(
            """select c.id, c.supplier_change_id, c.status, c.available_actions, c.provider_id, c.removed, c.added,
                      bk.provider_code, bk.supplier_reference, bk.supplier_meta
               from public.booking_schedule_changes c join public.bookings bk on bk.id = c.booking_id
               where c.id = :c and c.booking_id = :b for update of c""", {"c": change_id, "b": booking_id})).first()
    if row is None:
        raise NotFound("Schedule change not found")
    if row.status != "pending":
        raise Conflict(f"This change is already {row.status}")
    if b.status not in LIVE:
        raise Conflict("This booking can no longer be changed")
    if row.available_actions and "accept" not in row.available_actions:
        raise Conflict("The airline does not allow this change to be accepted online; contact support")
    config = await provider_by_code(uow, row.provider_code)
    if config is None:
        raise Conflict("The booking's supplier connection no longer exists")
    rt = runtime()
    order_ref = str((row.supplier_meta or {}).get("order_id") or row.supplier_reference)
    try:
        await call_provider(rt.db, rt.redis, config, "accept_change", lambda prov: cast(
            ScheduleChangeProvider, prov).accept_change(row.supplier_change_id))
        journeys = await call_provider(rt.db, rt.redis, config, "itinerary", lambda prov: cast(
            ScheduleChangeProvider, prov).itinerary(order_ref, row.supplier_meta))
    except SupplierRejected as exc:
        raise Conflict(f"The airline did not accept the change: {exc}") from exc
    except SupplierUnavailable as exc:
        raise Conflict("The airline could not be reached. Please try again shortly.") from exc
    await _replace_itinerary(uow, booking_id, journeys)
    user_id = uow.principal.user_id if uow.principal else None
    async with uow.system():
        await uow.execute(
            """update public.booking_schedule_changes set status = 'accepted', resolved_at = now(), resolved_by = :u
               where id = :id""", {"id": row.id, "u": user_id})
    await audit.record(uow, action="booking.schedule_change_accepted", resource_type="booking",
                       resource_id=booking_id, tenant_id=b.tenant_id,
                       after={"change_id": str(row.id), "itinerary": [journey_json(j) for j in journeys]})


async def _replace_itinerary(uow: UnitOfWork, booking_id: UUID, journeys: list[Journey]) -> None:
    import json

    async with uow.system():
        for seq, j in enumerate(journeys, start=1):
            data = journey_json(j)
            updated = (await uow.execute(
                """update public.booking_items
                      set origin = :o, destination = :d, departure_at = :dep, arrival_at = :arr,
                          details = details || cast(:patch as jsonb)
                    where booking_id = :b and sequence = :seq returning id""",
                {"b": booking_id, "seq": seq, "o": j.origin, "d": j.destination, "dep": j.departure_at,
                 "arr": j.arrival_at,
                 "patch": json.dumps({"segments": data["segments"], "duration_minutes": j.duration_minutes})},
            )).first()
            if updated is None:
                await uow.execute(
                    """insert into public.booking_items
                         (booking_id, sequence, origin, destination, departure_at, arrival_at, details)
                       values (:b, :seq, :o, :d, :dep, :arr, cast(:details as jsonb))""",
                    {"b": booking_id, "seq": seq, "o": j.origin, "d": j.destination, "dep": j.departure_at,
                     "arr": j.arrival_at, "details": json.dumps({"segments": data["segments"],
                                                                 "duration_minutes": j.duration_minutes})})
        await uow.execute("delete from public.booking_items where booking_id = :b and sequence > :n",
                          {"b": booking_id, "n": len(journeys)})
