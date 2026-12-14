"""Transactional notifications via an outbox: written with the business change,
delivered by a job (and a sweeper for anything missed)."""

import asyncio
import json
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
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
                          "Total paid: {total} {currency}.\n\nTickets follow shortly.\n\n{brand}"),
    "booking_ticketed": ("Your e-tickets for {reference}",
                         "Hi {name},\n\nYour tickets for {reference} ({route}) are issued:\n"
                         "{tickets}\n\nSafe travels!\n\n{brand}"),
    "booking_failed": ("We could not complete booking {reference}",
                       "Hi {name},\n\nThe airline could not confirm booking {reference}. "
                       "Your card was not charged.\n\nReason: {reason}\n\n{brand}"),
    "schedule_change": ("The airline changed your flights for {reference}",
                        "Hi {name},\n\nThe airline has changed the schedule of booking {reference}.\n\n"
                        "Was: {was}\nNow: {now}\n\nPlease open your trip to accept the new times, or request a "
                        "cancellation if they no longer work for you. Times are local to each airport.\n\n{brand}"),
    "payment_link": ("Complete your booking {reference}",
                     "Hi {name},\n\nYour booking {reference} ({route}) is reserved for {total} {currency}.\n\n"
                     "Pay securely by card here:\n{link}\n\nThis price is held until {expires}; "
                     "after that the link stops working and we will need to book again.\n\n{brand}"),
    "stay_confirmed": ("Booking {reference} confirmed",
                       "Hi {name},\n\nYour booking {reference} ({route}) is confirmed. "
                       "Supplier reference: {supplier_reference}.\n"
                       "Total paid: {total} {currency}.\n\nYour vouchers follow shortly.\n\n{brand}"),
    "deposit_confirmed": ("Booking {reference} confirmed: deposit received",
                          "Hi {name},\n\nYour booking {reference} ({route}) is confirmed. "
                          "Supplier reference: {supplier_reference}.\n"
                          "Deposit paid: {deposit} {currency}.\n"
                          "Balance to pay: {balance} {currency} by {balance_due}.\n\n"
                          "Pay the balance from your trip page (or Find my booking with your reference). Your "
                          "vouchers follow once it is paid. If the balance is not paid by then, the cruise line may "
                          "cancel the booking and keep the deposit.\n\n{brand}"),
    "balance_due": ("Balance due for {reference} by {balance_due}",
                    "Hi {name},\n\nA reminder that the balance of {balance} {currency} for booking {reference} "
                    "({route}) is due by {balance_due}.\n\nPay it from your trip page (or Find my booking with "
                    "your reference). If it is not paid in time, the cruise line may cancel the booking and keep "
                    "the deposit of {deposit} {currency}.\n\n{brand}"),
    "stay_vouchers": ("Your vouchers for {reference}",
                      "Hi {name},\n\nYour vouchers for {reference} ({route}) are issued:\n"
                      "{tickets}\n\nShow them on arrival. Have a great trip!\n\n{brand}"),
    "stay_failed": ("We could not complete booking {reference}",
                    "Hi {name},\n\nThe supplier could not confirm booking {reference}. "
                    "Your card was not charged.\n\nReason: {reason}\n\n{brand}"),
    "booking_cancelled": ("Booking {reference} cancelled",
                          "Hi {name},\n\nBooking {reference} is cancelled. Refund: {refund} {currency}.\n\n{brand}"),
    "partner_application_received": ("We received your partner application",
                                     "Hi {name},\n\nThank you for applying to partner with Flyzenia as {legal_name}. "
                                     "Our team will review your application and contact you shortly."),
    "partner_invitation": ("You're invited to join {partner} on Flyzenia",
                           "Hi {name},\n\n{inviter} has invited you to join {partner} on Flyzenia as {role}.\n\n"
                           "Accept the invitation and set your password:\n{link}\n\n"
                           "The link works once and expires in 24 hours."),
    "partner_invitation_existing": ("You're invited to join {partner} on Flyzenia",
                                    "Hi {name},\n\n{inviter} has invited you to join {partner} on Flyzenia as {role}."
                                    "\n\nYou already have a Flyzenia account. Sign in with your usual email and "
                                    "password, then accept or decline the invitation:\n{link}\n\n"
                                    "Nothing changes on your account unless you accept. If you accept, this sign-in "
                                    "becomes your login for {partner}; your past bookings stay in your account."),
    "scheduled_report": ("Report: {name} ({period})",
                         "Hello,\n\nYour saved report \"{name}\" for {period}:\n\n{table}\n\n"
                         "See every column, or download a CSV, in the console: {link}\n\n"
                         "To stop these emails, change the schedule under Reports → Saved reports."),
    "chargeback_recovered": ("Chargeback on booking {reference} charged to your wallet",
                             "Hello,\n\nThe card payment for booking {reference} was charged back by the cardholder's "
                             "bank (reason {reason_code}) and the dispute was lost. As agreed in your terms, "
                             "{amount} {currency} has been debited from your wallet. Contact us if you have evidence "
                             "the bank should see."),
    "credit_note_issued": ("Credit note {credit_note_number} on invoice {invoice_number}",
                           "Hello,\n\nWe have issued credit note {credit_note_number} for {amount} {currency} against "
                           "invoice {invoice_number}.\nReason: {reason}\n\nStill outstanding on the invoice: "
                           "{outstanding} {currency}. Your statement in the partner portal shows the details."),
    "bank_transfer_credited": ("Your wallet top-up {reference} has arrived",
                               "Hello,\n\nWe received your bank transfer {reference} and credited {received} "
                               "{currency} to your wallet."),
    "bank_transfer_rejected": ("We could not match your bank transfer {reference}",
                               "Hello,\n\nWe could not credit your bank transfer {reference} ({amount} {currency}) "
                               "to your wallet.\n\nReason: {reason}\n\nPlease contact us if you have already paid."),
    "reconciliation_mismatch": ("Ledger reconciliation found {count} mismatch(es)",
                                "Hello,\n\nReconciliation run {run_id} found {count} difference(s) between partner "
                                "funds and the ledger:\n\n{details}\n\nOpen Finance > Reconciliation in the "
                                "console to review."),
    "invoice_overdue": ("Invoice {invoice_number} is {days} days overdue",
                        "Hello,\n\nInvoice {invoice_number} was due on {due_date} and {outstanding} {currency} is "
                        "still outstanding. Please arrange payment quoting the invoice number.\n\n{consequence}"),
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
    "quote_updated": ("Updated price for your travel quote {reference}",
                      "Hi {name},\n\nThe airline has changed the price of the flights {agency} quoted for you:\n\n"
                      "{itinerary}\n\nWas: {previous_total} {currency}\nNow: {total} {currency}\n\n"
                      "Quote valid until {valid_until}. Prices are confirmed with the airline when you book.\n"
                      "Reply to {agent} to go ahead."),
    "booking_itinerary": ("Itinerary for booking {reference}",
                          "Hi {name},\n\nHere is your itinerary from {agency}.\n"
                          "Booking {reference}, airline reference {airline_reference}:\n\n{itinerary}\n\n"
                          "Have a good trip!"),
    "approval_requested": ("Approval needed: {traveller}'s trip {reference}",
                           "Hello,\n\n{traveller} needs approval for trip {reference}:\n  {route}\n"
                           "Total: {total} {currency}\n\nPolicy check:\n{issues}\n\nBusiness reason: {reason}\n\n"
                           "Approve or decline under Corporate → Approvals before {expires}. If the airline's "
                           "price has expired by then, approving finds the same flights again and books them as "
                           "long as the price has not gone up."),
    "approval_reminder": ("Reminder: {traveller}'s trip {reference} is waiting for approval",
                          "Hello,\n\n{traveller}'s trip {reference} ({route}, {total} {currency}) is still waiting "
                          "for your decision. Approve or decline under Corporate → Approvals before {expires}."),
    "approval_decided": ("Trip {reference} {decision}",
                         "Hello,\n\nThe trip {reference} for {traveller} ({route}) was {decision}.\n"
                         "Note: {note}\n\n{next}"),
    "staff_invitation": ("You're invited to join the {team} team",
                         "Hi {name},\n\nYou have been invited to the {team} operations console as {role}.\n\n"
                         "Set your password and sign in: {link}\n\nThis link can be used once. You will be asked "
                         "to set up two-factor authentication."),
    "tenant_invitation": ("You're invited to manage {brand}",
                          "Hi {name},\n\nYou have been invited to manage the {brand} travel storefront as {role}.\n\n"
                          "Set your password and sign in: {link}\n\nThis link can be used once."),
    "domain_approved": ("Your domain {domain} is approved",
                        "Hello {name},\n\nFlyzenia has approved {domain} for your website. Add these records at "
                        "your DNS provider:\n\n{records}\n\nWe check them every few minutes. Once they are in "
                        "place your website opens on {domain} with HTTPS. You can follow progress in the console "
                        "under My brand > Domains.\n\nThank you."),
    "domain_rejected": ("Your domain {domain} was not approved",
                        "Hello {name},\n\nFlyzenia could not approve {domain} for your website.\n\n"
                        "Reason: {reason}\n\nYou can ask again, or for another domain, in the console under "
                        "My brand > Domains.\n\nThank you."),
    "tenant_bill_issued": ("Subscription bill {bill_number}: {total} {currency} due {due_date}",
                           "Hello {name},\n\nYour white-label subscription bill {bill_number} for {period} is ready "
                           "in the console under Billing.\n\nTotal: {total} {currency}\nDue: {due_date}\n\n"
                           "Thank you."),
    "tenant_bill_overdue": ("Overdue: subscription bill {bill_number} ({days} days)",
                            "Hello {name},\n\nSubscription bill {bill_number} for {total} {currency} is {days} days "
                            "overdue. Please pay it now. If it is still unpaid, your storefront will be suspended on "
                            "{suspend_on}.\n\nIf you have already paid, please ignore this message."),
    "api_bill_issued": ("API bill {bill_number}: {total} {currency} due {due_date}",
                        "Hello,\n\nThe API usage bill {bill_number} for {client} ({period}) is ready in the "
                        "console under API access.\n\nRequests: {requests}\nTotal: {total} {currency}\n"
                        "Due: {due_date}\n\nThank you."),
    "api_bill_overdue": ("Overdue: API bill {bill_number} ({days} days)",
                         "Hello,\n\nAPI bill {bill_number} for {client} ({total} {currency}) is {days} days overdue. "
                         "Please pay it now. If it is still unpaid, the client's API keys will stop working on "
                         "{suspend_on}.\n\nIf you have already paid, please ignore this message."),
    "webhook_disabled": ("Webhook endpoint disabled for {client}",
                         "Hello,\n\nWe stopped sending webhooks to {url} for {client} because {failures} deliveries "
                         "in a row failed. Fix the endpoint, then turn it back on in the console under API access; "
                         "failed deliveries can be sent again from there.\n\nThank you."),
    "api_access_decided": ("Your API access request was {decision}",
                           "Hello,\n\nYour request for {what} was {decision}.\n\n{note}\n\n"
                           "You can see your API clients in the console under API access."),
    "api_key_created": ("New API key for {client}",
                        "Hello,\n\nA new API key \"{key_name}\" ({prefix}…) was created for {client} by {by}.\n"
                        "Scopes: {scopes}\n\nIf you did not expect this, revoke the key in the console under "
                        "API access and contact us."),
    "invoice_issued": ("Invoice {invoice_number}: {total} {currency} due {due_date}",
                       "Hello,\n\nInvoice {invoice_number} for your credit account activity from {period} is "
                       "ready in the console under Invoices & statements.\n\nTotal: {total} {currency}\n"
                       "Due: {due_date}\n\nThank you for your business."),
    "support_ticket_created": ("[{reference}] We received your request: {subject}",
                               "Hi {name},\n\nThanks for contacting us. Your request {reference} is logged and our "
                               "support team will reply within {sla}.\n\nYou can reply to this ticket from your "
                               "account at any time.\n\n{brand}"),
    "password_changed": ("Your password was changed",
                         "Hi {name},\n\nThe password for {email} was changed on {when}.\n\n"
                         "If this wasn't you, reset your password from the sign-in page straight away and tell "
                         "your administrator.\n\n{brand}"),
    "support_reply": ("[{reference}] Re: {subject}",
                      "Hi {name},\n\n{message}\n\n-\nTicket {reference} is now {status}. Reply from your account "
                      "to continue the conversation.\n\n{brand}"),
    "partner_closed": ("{partner} has been closed",
                       "Hi {name},\n\nYour partner account {partner_code} is closed.\n\nReason: {reason}"),
}


REDACTED = "[one-time link removed after delivery]"


def _redact(payload: dict[str, Any]) -> dict[str, Any]:
    """Drop one-time sign-in tokens (invitations, accept links) once the email has left: the outbox must not
    keep usable credentials."""
    return {k: REDACTED if isinstance(v, str) and ("token_hash=" in v or "token=" in v) else v
            for k, v in payload.items()}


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


def _send_smtp(recipient: str, subject: str, body: str, sender_name: str | None = None,
               reply_to: str | None = None) -> None:
    s = runtime().settings
    msg = EmailMessage()
    sender = s.mail_from
    if sender_name:
        # White-label brands send under their own name from the platform's address (SPF/DKIM stay valid).
        sender = formataddr((sender_name, parseaddr(s.mail_from)[1]))
    msg["From"], msg["To"], msg["Subject"] = sender, recipient, subject
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(body)
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=10) as smtp:
        if s.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if s.smtp_username and s.smtp_password:
            smtp.login(s.smtp_username, s.smtp_password.get_secret_value())
        smtp.send_message(msg)


@job("notifications.deliver")
async def deliver(notification_id: str) -> None:
    rt = runtime()
    async with rt.db.unit_of_work(None) as uow:
        n = (await uow.execute(
            """select o.id, o.template, o.recipient, o.payload, t.kind::text as tenant_kind, b.display_name,
                      b.support_email::text as support_email
               from public.notifications_outbox o
               left join public.tenants t on t.id = o.tenant_id
               left join public.tenant_branding b on b.tenant_id = o.tenant_id
               where o.id = :id and o.status = 'pending' for update of o skip locked""",
            {"id": notification_id})).first()
        if n is None:
            return
        subject_t, body_t = TEMPLATES[n.template]
        white_label = n.tenant_kind == "white_label" and bool(n.display_name)
        payload = {"brand": n.display_name if white_label else "The Flyzenia team", **n.payload}
        # A partner's own brand (payload _from_name/_reply_to) wins over the tenant's.
        from_name = payload.get("_from_name") or (n.display_name if white_label else None)
        reply_to = payload.get("_reply_to") or (n.support_email if white_label else None)
        try:
            if rt.settings.smtp_enabled:
                await asyncio.to_thread(_send_smtp, n.recipient, subject_t.format(**payload), body_t.format(**payload),
                                        from_name, reply_to)
            await uow.execute("update public.notifications_outbox set status = 'sent', sent_at = now(), "
                              "attempts = attempts + 1, payload = cast(:p as jsonb) where id = :id",
                              {"id": n.id, "p": json.dumps(_redact(dict(n.payload)), default=str)})
        except Exception as exc:
            log.warning("notification_failed", notification_id=str(n.id), error=str(exc))
            await uow.execute(
                "update public.notifications_outbox set attempts = attempts + 1, last_error = :e, "
                "status = case when attempts + 1 >= 5 then 'failed' else 'pending' end, "
                "payload = case when attempts + 1 >= 5 then cast(:p as jsonb) else payload end where id = :id",
                {"id": n.id, "e": str(exc)[:500], "p": json.dumps(_redact(dict(n.payload)), default=str)})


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
