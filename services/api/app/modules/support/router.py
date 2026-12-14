"""Support cases (blueprint §7 "Support").

Who sees what (mirrors RLS on public.support_tickets):
* platform staff with support.read: every ticket; support.manage: reply, internal notes, assign, change status
* partner users with support.read at their partner: the partner's tickets (reply, close)
* anyone signed in: tickets they raised (reply, close)
Internal notes are visible to platform support only. Staff replies email the requester and move the ticket to
"waiting on requester"; a requester's reply reopens it. First-response SLA by priority.
"""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, EmailStr, Field, model_validator

from app.core import audit, ratelimit
from app.core.auth import CurrentPrincipal
from app.core.context import get_request_info
from app.core.db import UnitOfWork, Uow
from app.core.errors import Forbidden, NotFound, Unauthenticated, Unprocessable
from app.core.permissions import enforce_staff_mfa
from app.modules.notifications.service import queue_email
from app.modules.sales.context import storefront_host

router = APIRouter(prefix="/v1/support", tags=["support"])

Status = Literal["open", "in_progress", "waiting_on_requester", "resolved", "closed"]
Priority = Literal["low", "normal", "high", "urgent"]
Category = Literal["booking_change", "cancellation_refund", "payment", "schedule_change", "ticketing", "account",
                   "technical", "other"]
SLA_HOURS: dict[str, int] = {"urgent": 4, "high": 8, "normal": 24, "low": 72}
ACTIVE: tuple[str, ...] = ("open", "in_progress", "waiting_on_requester")


# ------------------------------------------------------------------ schemas --
class TicketRow(BaseModel):
    id: UUID
    reference: str
    subject: str
    category: str
    priority: str
    status: str
    requester_name: str
    requester_email: str | None
    partner_name: str | None
    tenant_name: str
    booking_id: UUID | None
    booking_reference: str | None
    assigned_to_user_id: UUID | None
    assigned_to_name: str | None
    sla_due_at: datetime
    sla_breached: bool = Field(description="No staff response yet and the first-response SLA has passed")
    first_response_at: datetime | None
    last_message_at: datetime
    last_message_by: str
    message_count: int
    created_at: datetime
    amendment: dict[str, Any] | None = Field(None, description="Structured change request, if this is one")


class TicketCounts(BaseModel):
    open: int
    in_progress: int
    waiting_on_requester: int
    resolved: int
    closed: int
    overdue: int
    unassigned: int


class TicketList(BaseModel):
    items: list[TicketRow]
    total: int
    counts: TicketCounts
    view: Literal["staff", "partner", "requester"]


class MessageOut(BaseModel):
    id: UUID
    author_kind: str
    author_name: str | None
    body: str
    is_internal: bool
    created_at: datetime


class BookingBrief(BaseModel):
    id: UUID
    reference: str
    status: str
    route: str | None
    departure_at: datetime | None
    currency: str
    total_amount: Decimal


class TicketDetail(TicketRow):
    resolved_at: datetime | None
    updated_at: datetime
    booking: BookingBrief | None
    messages: list[MessageOut]
    can_manage: bool
    can_reply: bool


class Assignee(BaseModel):
    id: UUID
    name: str


class AmendmentIn(BaseModel):
    """A change to a booked trip. Support staff make it with the airline and reply with any fare difference."""
    kind: Literal["name_correction", "date_change"]
    passenger_sequence: int | None = Field(None, ge=1, le=9, description="Name correction: which passenger")
    given_name: str | None = Field(None, min_length=1, max_length=100, description="Name correction: as on passport")
    family_name: str | None = Field(None, min_length=1, max_length=100)
    journey: int | None = Field(None, ge=1, le=4, description="Date change: which journey (1 = outbound)")
    new_date: date | None = Field(None, description="Date change: preferred new travel date")
    flexible_days: int = Field(0, ge=0, le=7, description="Date change: days either side that are acceptable")

    @model_validator(mode="after")
    def _complete(self) -> "AmendmentIn":
        if self.kind == "name_correction" and not (self.passenger_sequence and self.given_name and self.family_name):
            raise ValueError("A name correction needs the passenger and their corrected given and family names")
        if self.kind == "date_change" and not (self.journey and self.new_date):
            raise ValueError("A date change needs the journey and the new date")
        return self


class TicketCreate(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    category: Category = "other"
    priority: Priority = "normal"
    booking_reference: str | None = Field(None, max_length=20)
    message: str = Field(min_length=1, max_length=20000)
    amendment: AmendmentIn | None = Field(None, description="Ask for a name correction or date change on the booking")
    # Staff only: raise the ticket on someone's behalf (phone call, email)
    requester_name: str | None = Field(None, min_length=2, max_length=200)
    requester_email: EmailStr | None = None


class ContactIn(BaseModel):
    """A website visitor's message from the brand's Contact page."""

    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    subject: str = Field(min_length=3, max_length=200)
    category: Category = "other"
    booking_reference: str | None = Field(None, max_length=20)
    message: str = Field(min_length=10, max_length=5000)


class ContactOut(BaseModel):
    reference: str


class MessageCreate(BaseModel):
    body: str = Field(min_length=1, max_length=20000)
    internal: bool = Field(False, description="Internal note, visible to platform support only")
    status: Status | None = Field(None, description="Staff: status after this reply (default: waiting on requester)")


class TicketPatch(BaseModel):
    status: Status | None = None
    priority: Priority | None = None
    category: Category | None = None
    assigned_to_user_id: UUID | None = None
    unassign: bool = False


# ------------------------------------------------------------------- access --
class Viewer:
    def __init__(self, user_id: UUID, kind: Literal["staff", "partner", "requester"], partner_id: UUID | None,
                 can_manage: bool) -> None:
        self.user_id, self.kind, self.partner_id, self.can_manage = user_id, kind, partner_id, can_manage


async def _viewer(uow: UnitOfWork) -> Viewer:
    p = uow.principal
    if p is None:
        raise Unauthenticated()
    if await uow.has_permission("support.read"):
        enforce_staff_mfa(uow)
        return Viewer(p.user_id, "staff", None, await uow.has_permission("support.manage"))
    if p.partner_id and await uow.has_permission("support.read", "partner", p.partner_id):
        return Viewer(p.user_id, "partner", p.partner_id, False)
    return Viewer(p.user_id, "requester", p.partner_id, False)


def _scope_sql(v: Viewer) -> tuple[str, dict[str, Any]]:
    if v.kind == "staff":
        return "true", {}
    if v.kind == "partner":
        return "(t.partner_id = :scope_partner or t.requester_user_id = :scope_user)", {
            "scope_partner": v.partner_id, "scope_user": v.user_id}
    return "t.requester_user_id = :scope_user", {"scope_user": v.user_id}


_ROW_SQL = """
    select t.id, t.reference, t.subject, t.category, t.priority::text as priority, t.status::text as status,
           t.requester_name, t.requester_email::text as requester_email,
           coalesce(p.trading_name, p.legal_name) as partner_name, tn.name as tenant_name,
           t.booking_id, b.reference as booking_reference, t.assigned_to_user_id,
           coalesce(a.full_name, a.email::text) as assigned_to_name, t.sla_due_at,
           (t.first_response_at is null and t.status in ('open', 'in_progress') and t.sla_due_at < now())
             as sla_breached,
           t.first_response_at, t.last_message_at, t.last_message_by,
           (select count(*) from public.support_messages m where m.ticket_id = t.id
              and m.author_kind <> 'system' and (not m.is_internal or :staff)) as message_count,
           t.created_at, t.amendment {extra}
    from public.support_tickets t
    join public.tenants tn on tn.id = t.tenant_id
    left join public.b2b_partners p on p.id = t.partner_id
    left join public.bookings b on b.id = t.booking_id
    left join public.user_profiles a on a.id = t.assigned_to_user_id
"""


async def _load(uow: UnitOfWork, v: Viewer, ticket_id: UUID) -> Any:
    scope, params = _scope_sql(v)
    async with uow.system():
        row = (await uow.execute(
            _ROW_SQL.format(extra=", t.resolved_at, t.updated_at, t.requester_user_id, t.tenant_id")
            + f" where t.id = :id and {scope}", {"id": ticket_id, "staff": v.kind == "staff", **params},
        )).mappings().first()
    if row is None:
        raise NotFound("Ticket not found")
    return row


async def _detail(uow: UnitOfWork, v: Viewer, ticket_id: UUID) -> TicketDetail:
    row = await _load(uow, v, ticket_id)
    async with uow.system():
        messages = (await uow.execute(
            """select m.id, m.author_kind, coalesce(u.full_name, u.email::text) as author_name, m.body,
                      m.is_internal, m.created_at
               from public.support_messages m left join public.user_profiles u on u.id = m.author_user_id
               where m.ticket_id = :id and (not m.is_internal or :staff) order by m.created_at, m.id""",
            {"id": ticket_id, "staff": v.kind == "staff"})).mappings().all()
        booking = None
        if row["booking_id"]:
            b = (await uow.execute(
                """select b.id, b.reference, b.status::text as status, b.currency, b.total_amount,
                          (select string_agg(i.origin || '→' || i.destination, ', ' order by i.sequence)
                             from public.booking_items i where i.booking_id = b.id) as route,
                          (select min(i.departure_at) from public.booking_items i where i.booking_id = b.id)
                            as departure_at
                   from public.bookings b where b.id = :id""", {"id": row["booking_id"]})).mappings().first()
            booking = BookingBrief(**b) if b else None
    fields = {k: v_ for k, v_ in row.items() if k not in ("requester_user_id", "tenant_id")}
    return TicketDetail(**fields, booking=booking, messages=[MessageOut(**m) for m in messages],
                        can_manage=v.can_manage, can_reply=v.can_manage or v.kind != "staff")


async def _system_note(uow: UnitOfWork, ticket_id: UUID, user_id: UUID, text: str) -> None:
    await uow.execute(
        "insert into public.support_messages (ticket_id, author_user_id, author_kind, body, is_internal) "
        "values (:t, :u, 'system', :b, false)", {"t": ticket_id, "u": user_id, "b": text})


async def _notify_requester(uow: UnitOfWork, row: Any, template: str, message_id: UUID, **extra: Any) -> None:
    if not row["requester_email"]:
        return
    await queue_email(uow, tenant_id=row["tenant_id"], template=template, recipient=row["requester_email"],
                      dedupe_key=f"{template}:{message_id}",
                      payload={"name": row["requester_name"], "reference": row["reference"],
                               "subject": row["subject"], **extra})


# --------------------------------------------------------------- endpoints --
@router.get("/tickets", response_model=TicketList, summary="Support tickets the caller may see")
async def list_tickets(principal: CurrentPrincipal, uow: Uow,
                       status: Literal["active", "open", "in_progress", "waiting_on_requester", "resolved",
                                       "closed", "all"] = "active",
                       priority: Priority | None = None, category: Category | None = None,
                       assigned: Literal["me", "unassigned"] | None = None, overdue: bool = False,
                       q: str | None = Query(None, max_length=100), booking_id: UUID | None = None,
                       limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)) -> TicketList:
    v = await _viewer(uow)
    scope, params = _scope_sql(v)
    where = [scope,
             "(cast(:priority as text) is null or t.priority::text = :priority)",
             "(cast(:category as text) is null or t.category = :category)",
             "(cast(:booking as uuid) is null or t.booking_id = :booking)",
             "(cast(:q as text) is null or t.reference ilike :like or t.subject ilike :like "
             "or t.requester_name ilike :like or t.requester_email::text ilike :like or b.reference ilike :like)"]
    if status == "active":
        where.append("t.status in ('open', 'in_progress', 'waiting_on_requester')")
    elif status != "all":
        where.append("t.status::text = :status")
    if assigned == "me":
        where.append("t.assigned_to_user_id = :me")
    elif assigned == "unassigned":
        where.append("t.assigned_to_user_id is null")
    if overdue:
        where.append("t.first_response_at is null and t.status in ('open', 'in_progress') and t.sla_due_at < now()")
    args = {**params, "priority": priority, "category": category, "booking": booking_id, "q": q,
            "like": f"%{q}%" if q else None, "status": status, "me": v.user_id, "staff": v.kind == "staff"}
    order = ("case t.priority when 'urgent' then 0 when 'high' then 1 when 'normal' then 2 else 3 end, "
             "t.last_message_at desc")
    async with uow.system():
        rows = (await uow.execute(
            _ROW_SQL.format(extra="") + " where " + " and ".join(where)
            + f" order by {order} limit :limit offset :offset", {**args, "limit": limit, "offset": offset},
        )).mappings().all()
        total = (await uow.execute(
            "select count(*) from public.support_tickets t left join public.bookings b on b.id = t.booking_id "
            "where " + " and ".join(where), args)).scalar_one()
        c = (await uow.execute(
            f"""select count(*) filter (where t.status = 'open') as open,
                       count(*) filter (where t.status = 'in_progress') as in_progress,
                       count(*) filter (where t.status = 'waiting_on_requester') as waiting_on_requester,
                       count(*) filter (where t.status = 'resolved') as resolved,
                       count(*) filter (where t.status = 'closed') as closed,
                       count(*) filter (where t.first_response_at is null and t.status in ('open', 'in_progress')
                                        and t.sla_due_at < now()) as overdue,
                       count(*) filter (where t.assigned_to_user_id is null
                                        and t.status in ('open', 'in_progress', 'waiting_on_requester'))
                         as unassigned
                from public.support_tickets t where {scope}""", params)).mappings().one()
    return TicketList(items=[TicketRow(**r) for r in rows], total=total, counts=TicketCounts(**c), view=v.kind)


@router.post("/tickets", response_model=TicketDetail, status_code=201, summary="Raise a support ticket")
async def create_ticket(body: TicketCreate, principal: CurrentPrincipal, uow: Uow) -> TicketDetail:
    v = await _viewer(uow)
    booking = None
    if body.booking_reference:
        # Read with the caller's own rights: only a booking the caller can see may be attached.
        booking = (await uow.execute(
            "select id, tenant_id, partner_id, status::text as status from public.bookings where reference = upper(:r)",
            {"r": body.booking_reference.strip()})).first()
        if booking is None:
            raise Unprocessable(f"Booking {body.booking_reference} was not found")
    amendment, message = None, body.message
    if body.amendment is not None:
        amendment, summary = await _amendment(uow, body.amendment, booking)
        message = f"{summary}\n\n{body.message}"
    on_behalf = body.requester_name or body.requester_email
    if on_behalf and v.kind != "staff":
        raise Forbidden("Only support staff can raise a ticket on someone else's behalf")
    async with uow.system():
        me = (await uow.execute(
            "select coalesce(full_name, email::text) as name, email::text as email, tenant_id "
            "from public.user_profiles where id = :id", {"id": principal.user_id})).mappings().one()
        tenant_id = booking.tenant_id if booking else (principal.tenant_id or me["tenant_id"])
        partner_id = booking.partner_id if booking and v.kind == "staff" else principal.partner_id
        now = datetime.now(UTC)
        ticket_id = (await uow.execute(
            """insert into public.support_tickets
                 (tenant_id, partner_id, requester_user_id, requester_name, requester_email, booking_id, subject,
                  category, priority, created_by_user_id, sla_due_at, last_message_at, last_message_by, amendment)
               values (:tenant, :partner, :requester, :name, :email, :booking, :subject, :category,
                       cast(:priority as public.support_priority), :by, :sla, :now, :last_by,
                       cast(:amendment as jsonb))
               returning id""",
            {"tenant": tenant_id, "partner": partner_id, "requester": None if on_behalf else principal.user_id,
             "name": body.requester_name or me["name"], "email": body.requester_email or me["email"],
             "booking": booking.id if booking else None, "subject": body.subject.strip(),
             "category": "booking_change" if amendment else body.category, "priority": body.priority,
             "by": principal.user_id, "amendment": json.dumps(amendment) if amendment else None,
             "sla": now + timedelta(hours=SLA_HOURS[body.priority]), "now": now,
             "last_by": "staff" if on_behalf else "requester"})).scalar_one()
        message_id = (await uow.execute(
            "insert into public.support_messages (ticket_id, author_user_id, author_kind, body) "
            "values (:t, :u, :k, :b) returning id",
            {"t": ticket_id, "u": principal.user_id, "k": "staff" if on_behalf else "requester",
             "b": message})).scalar_one()
    row = await _load(uow, v, ticket_id)   # staff see all; others are the requester or in the partner
    await _notify_requester(uow, row, "support_ticket_created", message_id,
                            sla=f"{SLA_HOURS[body.priority]} hours")
    await audit.record(uow, action="support.ticket_created", resource_type="support_ticket", resource_id=ticket_id,
                       tenant_id=tenant_id, after={"reference": row["reference"], "priority": body.priority,
                                                   "category": body.category, "booking": body.booking_reference,
                                                   "amendment": amendment})
    return await _detail(uow, v, ticket_id)


async def _amendment(uow: UnitOfWork, a: AmendmentIn, booking: Any) -> tuple[dict[str, Any], str]:
    """Check the change against the booking; returns what is stored and a line for the conversation."""
    if booking is None:
        raise Unprocessable("Give the booking reference for a change request", extra={"code": "amendment_booking"})
    if booking.status not in ("confirmed", "ticketed"):
        raise Unprocessable(f"Only a confirmed or ticketed trip can be changed; this one is {booking.status}",
                            extra={"code": "amendment_booking"})
    async with uow.system():
        if a.kind == "name_correction":
            pax = (await uow.execute(
                "select given_name, family_name from public.booking_passengers where booking_id = :b and sequence = :s",
                {"b": booking.id, "s": a.passenger_sequence})).first()
            if pax is None:
                raise Unprocessable("The booking has no such passenger", extra={"code": "amendment_passenger"})
            stored = a.model_dump(mode="json", include={"kind", "passenger_sequence", "given_name", "family_name"})
            stored["previous_name"] = f"{pax.given_name} {pax.family_name}"
            return stored, (f"Name correction for passenger {a.passenger_sequence}: {stored['previous_name']} → "
                            f"{a.given_name} {a.family_name}")
        journeys = (await uow.execute("select count(*) from public.booking_items where booking_id = :b",
                                      {"b": booking.id})).scalar_one()
    if a.journey is None or a.journey > journeys or a.new_date is None:
        raise Unprocessable("The booking has no such journey", extra={"code": "amendment_journey"})
    if a.new_date < datetime.now(UTC).date():
        raise Unprocessable("The new date is in the past", extra={"code": "amendment_date"})
    stored = a.model_dump(mode="json", include={"kind", "journey", "new_date", "flexible_days"})
    flex = f" (± {a.flexible_days} days)" if a.flexible_days else ""
    return stored, f"Date change for journey {a.journey}: travel on {a.new_date:%a %d %b %Y}{flex}"


@router.post("/contact", response_model=ContactOut, status_code=201,
             summary="Website Contact page: opens a support request with the brand (public; rate limited)")
async def contact(body: ContactIn, request: Request, uow: Uow) -> ContactOut:
    # The address is the shopper's own (forwarded by the storefront server, see core.middleware.client_ip).
    ip = get_request_info().ip_address or "unknown"
    await ratelimit.enforce("support-contact-ip", ip, limit=20, window_seconds=3600)
    await ratelimit.enforce("support-contact-sender", f"{ip}:{str(body.email).lower()}", limit=5, window_seconds=3600)
    host = storefront_host(request)
    if not host:
        raise Unprocessable("Send the storefront host")
    async with uow.system():
        tenant = (await uow.execute(
            """select t.id from public.tenant_domains d join public.tenants t on t.id = d.tenant_id
               where d.domain = :h and d.status = 'verified' and t.status = 'active'""", {"h": host})).scalar()
        if tenant is None:
            raise NotFound("No active storefront for this request")
        booking = None
        if body.booking_reference:
            # Attach the booking only when the reference and email match it, so nobody can pin a request to
            # someone else's booking.
            booking = (await uow.execute(
                """select id from public.bookings where reference = upper(:r) and tenant_id = :t
                     and lower(contact_email::text) = lower(:e)""",
                {"r": body.booking_reference.strip(), "t": tenant, "e": str(body.email)})).scalar()
        now = datetime.now(UTC)
        row = (await uow.execute(
            """insert into public.support_tickets
                 (tenant_id, requester_name, requester_email, booking_id, subject, category, priority, sla_due_at,
                  last_message_at, last_message_by)
               values (:t, :n, :e, :b, :s, :c, 'normal', :sla, :now, 'requester') returning id, reference""",
            {"t": tenant, "n": " ".join(body.name.split()), "e": str(body.email), "b": booking,
             "s": body.subject.strip(), "c": body.category, "sla": now + timedelta(hours=SLA_HOURS["normal"]),
             "now": now})).one()
        msg = body.message if booking or not body.booking_reference else (
            f"Booking reference given: {body.booking_reference.strip().upper()} (not matched to this email)\n\n"
            f"{body.message}")
        message_id = (await uow.execute(
            "insert into public.support_messages (ticket_id, author_kind, body) values (:t, 'requester', :b) "
            "returning id", {"t": row.id, "b": msg})).scalar_one()
    await queue_email(uow, tenant_id=tenant, template="support_ticket_created", recipient=str(body.email),
                      dedupe_key=f"support_ticket_created:{message_id}",
                      payload={"name": body.name, "reference": row.reference, "subject": body.subject,
                               "sla": f"{SLA_HOURS['normal']} hours"})
    await audit.record(uow, action="support.contact_received", resource_type="support_ticket", resource_id=row.id,
                       tenant_id=tenant, after={"reference": row.reference, "category": body.category,
                                                "booking_matched": booking is not None})
    return ContactOut(reference=row.reference)


@router.get("/tickets/{ticket_id}", response_model=TicketDetail, summary="Ticket with its conversation")
async def get_ticket(ticket_id: UUID, principal: CurrentPrincipal, uow: Uow) -> TicketDetail:
    return await _detail(uow, await _viewer(uow), ticket_id)


@router.post("/tickets/{ticket_id}/messages", response_model=TicketDetail, status_code=201,
             summary="Reply, or add an internal note (support staff)")
async def add_message(ticket_id: UUID, body: MessageCreate, principal: CurrentPrincipal, uow: Uow) -> TicketDetail:
    v = await _viewer(uow)
    row = await _load(uow, v, ticket_id)
    staff = v.kind == "staff"
    if staff and not v.can_manage:
        raise Forbidden("Missing permission 'support.manage'")
    if body.internal and not staff:
        raise Forbidden("Only support staff can add internal notes")
    if row["status"] == "closed" and not staff:
        raise Unprocessable("This ticket is closed; please raise a new one")
    now = datetime.now(UTC)
    async with uow.system():
        message_id = (await uow.execute(
            "insert into public.support_messages (ticket_id, author_user_id, author_kind, body, is_internal) "
            "values (:t, :u, :k, :b, :i) returning id",
            {"t": ticket_id, "u": principal.user_id, "k": "staff" if staff else "requester", "b": body.body,
             "i": body.internal})).scalar_one()
        if body.internal:
            new_status = body.status or row["status"]
        elif staff:
            new_status = body.status or "waiting_on_requester"
        else:
            new_status = "open" if row["status"] in ("waiting_on_requester", "resolved") else row["status"]
        await uow.execute(
            """update public.support_tickets set
                 status = cast(:status as public.support_status),
                 first_response_at = case when :public_staff and first_response_at is null then :now
                                          else first_response_at end,
                 resolved_at = case when :status in ('resolved', 'closed') then coalesce(resolved_at, :now)
                                    else null end,
                 last_message_at = case when :internal then last_message_at else :now end,
                 last_message_by = case when :internal then last_message_by else :by end
               where id = :id""",
            {"id": ticket_id, "status": new_status, "public_staff": staff and not body.internal, "now": now,
             "internal": body.internal, "by": "staff" if staff else "requester"})
        if new_status != row["status"]:
            await _system_note(uow, ticket_id, principal.user_id,
                               f"Status: {row['status'].replace('_', ' ')} → {new_status.replace('_', ' ')}")
    if staff and not body.internal:
        await _notify_requester(uow, row, "support_reply", message_id, message=body.body,
                                status=new_status.replace("_", " "))
    return await _detail(uow, v, ticket_id)


@router.patch("/tickets/{ticket_id}", response_model=TicketDetail,
              summary="Change status, priority, category or assignee (requesters may only close)")
async def update_ticket(ticket_id: UUID, body: TicketPatch, principal: CurrentPrincipal, uow: Uow) -> TicketDetail:
    v = await _viewer(uow)
    row = await _load(uow, v, ticket_id)
    changes = body.model_dump(exclude_unset=True, exclude={"unassign"})
    if body.unassign:
        changes["assigned_to_user_id"] = None
    if not changes:
        return await _detail(uow, v, ticket_id)
    if not v.can_manage:
        if set(changes) != {"status"} or changes["status"] not in ("closed", "resolved"):
            raise Forbidden("Missing permission 'support.manage'")
    notes: list[str] = []
    async with uow.system():
        if changes.get("assigned_to_user_id"):
            ok = (await uow.execute(
                "select app.has_permission_for(:u, 'support.manage')", {"u": changes["assigned_to_user_id"]}
            )).scalar()
            if not ok:
                raise Unprocessable("Tickets can only be assigned to support staff")
        sets, params = [], {"id": ticket_id, "now": datetime.now(UTC)}
        if "status" in changes and changes["status"] != row["status"]:
            sets += ["status = cast(:status as public.support_status)",
                     "resolved_at = case when :status in ('resolved', 'closed') then coalesce(resolved_at, :now) "
                     "else null end"]
            params["status"] = changes["status"]
            notes.append(f"Status: {row['status'].replace('_', ' ')} → {changes['status'].replace('_', ' ')}")
        if "priority" in changes and changes["priority"] != row["priority"]:
            sets += ["priority = cast(:priority as public.support_priority)",
                     "sla_due_at = created_at + make_interval(hours => :sla_hours)"]
            params.update(priority=changes["priority"], sla_hours=SLA_HOURS[changes["priority"]])
            notes.append(f"Priority: {row['priority']} → {changes['priority']}")
        if "category" in changes and changes["category"] != row["category"]:
            sets.append("category = :category")
            params["category"] = changes["category"]
            notes.append(f"Category: {row['category'].replace('_', ' ')} → {changes['category'].replace('_', ' ')}")
        if "assigned_to_user_id" in changes and changes["assigned_to_user_id"] != row["assigned_to_user_id"]:
            sets.append("assigned_to_user_id = :assignee")
            params["assignee"] = changes["assigned_to_user_id"]
            name = None
            if changes["assigned_to_user_id"]:
                name = (await uow.execute("select coalesce(full_name, email::text) from public.user_profiles "
                                          "where id = :u", {"u": changes["assigned_to_user_id"]})).scalar()
            notes.append(f"Assigned to {name}" if name else "Unassigned")
        if sets:
            await uow.execute(f"update public.support_tickets set {', '.join(sets)} where id = :id", params)
            for n in notes:
                await _system_note(uow, ticket_id, principal.user_id, n)
    if notes:
        await audit.record(uow, action="support.ticket_updated", resource_type="support_ticket",
                           resource_id=ticket_id, tenant_id=row["tenant_id"],
                           after={k: str(val) if val is not None else None for k, val in changes.items()})
    return await _detail(uow, v, ticket_id)


@router.get("/assignees", response_model=list[Assignee], summary="Staff who can handle tickets")
async def list_assignees(principal: CurrentPrincipal, uow: Uow) -> list[Assignee]:
    v = await _viewer(uow)
    if not v.can_manage:
        raise Forbidden("Missing permission 'support.manage'")
    async with uow.system():
        rows = (await uow.execute(
            """select u.id, coalesce(u.full_name, u.email::text) as name from public.user_profiles u
               where u.actor_type = 'platform_staff' and app.has_permission_for(u.id, 'support.manage')
               order by 2""")).mappings().all()
    return [Assignee(**r) for r in rows]
