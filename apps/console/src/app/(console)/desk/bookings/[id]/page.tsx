import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, inputClass, Submit } from "@/components/action-form";
import { JourneyRow } from "@/components/journey";
import { money, StatusBadge, when } from "@/lib/format";
import { cancelBooking, pay, sendItinerary } from "../../actions";
import { Loading, Row } from "../../ui";

const METHOD_LABEL: Record<string, string> = {
  wallet: "Wallet",
  credit: "Credit account",
  card: "Customer card",
};

export default function DeskBookingPage({ params }: PageProps<"/desk/bookings/[id]">) {
  return <Suspense fallback={<Loading />}><Booking params={params} /></Suspense>;
}

async function Booking({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const { data: b } = await api.GET("/v1/bookings/{booking_id}", { params: { path: { booking_id: id } } });
  if (!b) return <p className="text-sm">Booking not found or not visible to you. <Link href="/desk/bookings" className="underline">Back</Link></p>;
  const live = !["cancelled", "expired", "supplier_failed"].includes(b.status);
  const options = b.payment_options ?? [];
  return (
    <div className="flex flex-col gap-6 text-sm">
      <div className="flex items-center gap-4">
        <h1 className="font-mono text-2xl font-semibold">{b.reference}</h1>
        <StatusBadge status={b.status} />
        <span className="text-lg font-semibold">{money(b.total_amount, b.currency)}</span>
        <Link href={`/support?booking=${b.reference}`} className="ml-auto text-sm font-medium text-indigo-600 hover:underline">Raise a support ticket</Link>
      </div>
      <dl className="grid max-w-2xl grid-cols-[10rem_1fr] gap-y-1">
        <Row label="Customer"><Link href={`/desk/customers/${b.customer_id}`} className="font-medium text-indigo-600 hover:underline">{b.customer_name ?? "—"}</Link></Row>
        <Row label="Booked by">{b.booked_by_name ?? "—"}{b.team_name ? ` · ${b.team_name}` : ""}{b.branch_name ? ` · ${b.branch_name}` : ""}</Row>
        <Row label="Contact">{b.contact_email} {b.contact_phone}</Row>
        <Row label="Airline ref">{b.supplier_reference ?? "—"}</Row>
        {b.downstream_reference && <Row label="Your reference">{b.downstream_reference}</Row>}
        <Row label="Created">{when(b.created_at)}</Row>
        {b.status === "pending_payment" && <Row label="Pay by">{when(b.offer_expires_at)} UTC</Row>}
        {b.deposit && <Row label="Deposit">{money(b.deposit.amount, b.currency)}{b.can_pay ? " due now" : " paid"}</Row>}
        {b.deposit && (
          <Row label="Balance">
            {money(b.deposit.balance_amount, b.currency)}{" "}
            {b.deposit.balance_paid_at ? `paid ${when(b.deposit.balance_paid_at)}` : (
              <span className={b.deposit.overdue ? "font-semibold text-red-700" : "text-amber-700"}>
                {b.deposit.overdue ? "OVERDUE since" : "due by"} {when(b.deposit.balance_due_at)}; the customer pays it from their trip page
              </span>
            )}
          </Row>
        )}
        {b.quote_id && <Row label="From quote"><Link href={`/desk/quotes/${b.quote_id}`} className="font-medium text-indigo-600 hover:underline">View quote</Link></Row>}
        {b.failure_reason && <Row label="Problem">{b.failure_reason}</Row>}
        {b.cancelled_at && <Row label="Cancelled">{when(b.cancelled_at)} {b.cancellation_reason}</Row>}
        {b.customer_refund_amount && <Row label="Refund">{b.customer_refund_status} · {money(b.customer_refund_amount, b.currency)}</Row>}
      </dl>

      {b.partner_pricing && (
        <section className="max-w-2xl rounded-lg border p-4">
          <h2 className="mb-2 font-semibold">Your commercials</h2>
          <dl className="grid grid-cols-[14rem_1fr] gap-y-1">
            <Row label="Customer pays">{money(b.total_amount, b.currency)}</Row>
            <Row label="Your markup">{money(b.partner_pricing.agency_markup_amount, b.currency)}</Row>
            <Row label="Net (charged to wallet/credit)">{money(b.partner_pricing.net_amount, b.currency)}</Row>
            <Row label="Commission">{money(b.partner_pricing.commission_amount, b.currency)}
              {b.partner_pricing.commission_status ? ` · ${b.partner_pricing.commission_status}` : " · earned when ticketed"}</Row>
          </dl>
        </section>
      )}

      {b.can_pay && options.length > 0 && (
        <section className="max-w-2xl rounded-lg border border-amber-300 bg-amber-50 p-4">
          <h2 className="mb-2 font-semibold">Take payment</h2>
          <ActionForm action={pay} className="flex flex-col gap-2">
            <input type="hidden" name="booking_id" value={b.id} />
            <input type="hidden" name="action_key" value={newActionKey()} />
            {options.map((o, i) => (
              <label key={o.method} className="flex items-center gap-2">
                <input type="radio" name="method" value={o.method} defaultChecked={i === 0} />
                <span className="w-48">{METHOD_LABEL[o.method] ?? o.method}</span>
                <span className="font-medium">{money(o.amount, b.currency)}</span>
              </label>
            ))}
            {options.some((o) => o.method === "card") && (
              <select name="payment_token" className={`${inputClass} w-64`} aria-label="Card (only for card payments)">
                <option value="tok_visa">Test card: approved</option>
                <option value="tok_decline">Test card: declined</option>
              </select>
            )}
            <div><Submit>Pay</Submit></div>
          </ActionForm>
          <p className="mt-1 text-xs text-slate-500">
            Wallet and credit are charged the net amount; you collect your markup from the customer. A card payment
            charges the customer total and your markup is paid to you with your commission.
          </p>
        </section>
      )}

      <section className="flex max-w-4xl flex-col gap-3">
        <h2 className="font-semibold">Itinerary</h2>
        {b.items.map((i) => (
          <div key={i.sequence} className="rounded-lg border p-3">
            <JourneyRow journey={i} />
            <div className="mt-1 text-xs text-slate-500">{i.fare_brand} · {i.refundable ? "refundable" : "non-refundable"}</div>
          </div>
        ))}
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Passengers</h2>
        {b.passengers.map((p) => (
          <div key={p.id}>{p.title ? `${p.title.toUpperCase()} ` : ""}{p.given_name} {p.family_name} ({p.passenger_type})
            {p.document_number_masked ? ` · passport ${p.document_number_masked}` : ""}{p.ticket_number ? ` · ticket ${p.ticket_number}` : ""}</div>
        ))}
      </section>
      {b.payments.length > 0 && (
        <section>
          <h2 className="mb-2 font-semibold">Payments</h2>
          {b.payments.map((p) => (
            <div key={p.id}>{when(p.created_at)} · {p.status} · {money(p.amount, p.currency)}
              {Number(p.refunded_amount) > 0 ? ` · refunded ${money(p.refunded_amount, p.currency)}` : ""}{p.failure_message ? ` · ${p.failure_message}` : ""}</div>
          ))}
        </section>
      )}
      <section>
        <h2 className="mb-2 font-semibold">History</h2>
        {b.history.map((h, i) => <div key={i}>{when(h.occurred_at)} · {h.to_status.replaceAll("_", " ")}{h.reason ? ` · ${h.reason}` : ""}</div>)}
      </section>

      <div className="flex flex-wrap items-start gap-6">
        {live && (
          <ActionForm action={sendItinerary} className="flex items-center gap-2">
            <input type="hidden" name="booking_id" value={b.id} />
            <input name="email" type="email" placeholder={b.contact_email} aria-label="Send itinerary to" className={inputClass} />
            <Submit tone="plain">Email itinerary</Submit>
          </ActionForm>
        )}
        {b.can_cancel && (
          <ActionForm action={cancelBooking} className="flex items-center gap-2">
            <input type="hidden" name="booking_id" value={b.id} />
            <input type="hidden" name="action_key" value={newActionKey()} />
            <input name="reason" placeholder="Reason" className={inputClass} />
            <Submit tone="danger">Cancel booking</Submit>
          </ActionForm>
        )}
      </div>
    </div>
  );
}
