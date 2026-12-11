"""Transactional notifications via an outbox: written with the business change,
delivered by a job (and a sweeper for anything missed)."""

import asyncio
import json
import smtplib
from email.message import EmailMessage
from typing import Any
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.jobs import enqueue, job
from app.core.logging import get_logger
from app.core.runtime import runtime

log = get_logger(__name__)

TEMPLATES: dict[str, tuple[str, str]] = {
    "booking_confirmed": ("Booking {reference} confirmed",
                          "Hi {name},\n\nYour booking {reference} ({route}) is confirmed. "
                          "Airline reference: {supplier_reference}.\n"
                          "Total paid: {total} {currency}.\n\nTickets follow shortly."),
    "booking_ticketed": ("Your e-tickets for {reference}",
                         "Hi {name},\n\nYour tickets for {reference} ({route}) are issued:\n"
                         "{tickets}\n\nSafe travels!"),
    "booking_failed": ("We could not complete booking {reference}",
                       "Hi {name},\n\nThe airline could not confirm booking {reference}. "
                       "Your card was not charged.\n\nReason: {reason}"),
    "booking_cancelled": ("Booking {reference} cancelled",
                          "Hi {name},\n\nBooking {reference} is cancelled. Refund: {refund} {currency}."),
    "partner_application_received": ("We received your partner application",
                                     "Hi {name},\n\nThank you for applying to partner with Flyzenia as {legal_name}. "
                                     "Our team will review your application and contact you shortly."),
    "partner_invitation": ("You're invited to join {partner} on Flyzenia",
                           "Hi {name},\n\n{inviter} has invited you to join {partner} on Flyzenia as {role}.\n\n"
                           "Accept the invitation and set your password:\n{link}\n\n"
                           "The link works once and expires in 24 hours."),
    "partner_activated": ("{partner} is active on Flyzenia",
                          "Hi {name},\n\nYour partner account {partner_code} is approved and active. "
                          "Sign in to get started: {link}"),
    "partner_rejected": ("Your Flyzenia partner application",
                         "Hi {name},\n\nWe are unable to approve the partner application for {partner} at this time."
                         "\n\nReason: {reason}"),
    "partner_suspended": ("{partner} has been suspended",
                          "Hi {name},\n\nYour partner account {partner_code} is suspended and its users cannot "
                          "book until it is reinstated.\n\nReason: {reason}\n\nPlease contact support."),
    "quote_sent": ("Your travel quote {reference} from {agency}",
                   "Hi {name},\n\n{agency} has prepared this quote for you:\n\n{itinerary}\n\n"
                   "Total: {total} {currency}\nQuote valid until {valid_until}. Prices are confirmed with the "
                   "airline when you book.\n{notes}\nReply to {agent} to go ahead."),
    "booking_itinerary": ("Itinerary for booking {reference}",
                          "Hi {name},\n\nHere is your itinerary from {agency}.\n"
                          "Booking {reference}, airline reference {airline_reference}:\n\n{itinerary}\n\n"
                          "Have a good trip!"),
    "approval_requested": ("Approval needed: {traveller}'s trip {reference}",
                           "Hello,\n\n{traveller} needs approval for trip {reference}:\n  {route}\n"
                           "Total: {total} {currency}\n\nPolicy check:\n{issues}\n\nBusiness reason: {reason}\n\n"
                           "Approve or decline under Corporate → Approvals before {expires}, when the airline's "
                           "price expires."),
    "approval_decided": ("Trip {reference} {decision}",
                         "Hello,\n\nThe trip {reference} for {traveller} ({route}) was {decision}.\n"
                         "Note: {note}\n\n{next}"),
    "invoice_issued": ("Invoice {invoice_number}: {total} {currency} due {due_date}",
                       "Hello,\n\nInvoice {invoice_number} for your credit account activity from {period} is "
                       "ready in the console under Invoices & statements.\n\nTotal: {total} {currency}\n"
                       "Due: {due_date}\n\nThank you for your business."),
    "partner_closed": ("{partner} has been closed",
                       "Hi {name},\n\nYour partner account {partner_code} is closed.\n\nReason: {reason}"),
}


async def queue_email(uow: UnitOfWork, *, tenant_id: UUID, template: str, recipient: str,
                      payload: dict[str, Any], dedupe_key: str) -> None:
    async with uow.system():
        row = (await uow.execute(
            """insert into public.notifications_outbox (tenant_id, template, recipient, payload, dedupe_key)
               values (:t, :tpl, :to, cast(:p as jsonb), :k) on conflict (dedupe_key) do nothing returning id""",
            {"t": tenant_id, "tpl": template, "to": recipient, "p": json.dumps(payload, default=str), "k": dedupe_key},
        )).first()
    if row:
        enqueue(uow, "notifications.deliver", notification_id=str(row.id))


def _send_smtp(recipient: str, subject: str, body: str) -> None:
    s = runtime().settings
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.mail_from, recipient, subject
    msg.set_content(body)
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=10) as smtp:
        smtp.send_message(msg)


@job("notifications.deliver")
async def deliver(notification_id: str) -> None:
    rt = runtime()
    async with rt.db.unit_of_work(None) as uow:
        n = (await uow.execute(
            "select id, template, recipient, payload from public.notifications_outbox "
            "where id = :id and status = 'pending' for update skip locked", {"id": notification_id})).first()
        if n is None:
            return
        subject_t, body_t = TEMPLATES[n.template]
        try:
            if rt.settings.smtp_enabled:
                await asyncio.to_thread(_send_smtp, n.recipient, subject_t.format(**n.payload),
                                        body_t.format(**n.payload))
            await uow.execute("update public.notifications_outbox set status = 'sent', sent_at = now(), "
                              "attempts = attempts + 1 where id = :id", {"id": n.id})
        except Exception as exc:
            log.warning("notification_failed", notification_id=str(n.id), error=str(exc))
            await uow.execute(
                "update public.notifications_outbox set attempts = attempts + 1, last_error = :e, "
                "status = case when attempts + 1 >= 5 then 'failed' else 'pending' end where id = :id",
                {"id": n.id, "e": str(exc)[:500]})


@job("notifications.sweep")
async def sweep() -> int:
    rt = runtime()
    async with rt.db.unit_of_work(None) as uow:
        ids = (await uow.execute(
            "select id from public.notifications_outbox where status = 'pending' "
            "and created_at < now() - interval '1 minute' order by created_at limit 100")).scalars().all()
    for nid in ids:
        await deliver(str(nid))
    return len(ids)
