import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, inputClass, Submit } from "@/components/action-form";
import { BookForm } from "@/components/book-form";
import { JourneyRow } from "@/components/journey";
import { money, QuoteBadge, when } from "@/lib/format";
import { cancelQuote, repriceQuote, sendQuote } from "../../actions";
import { DeskRefused, Loading, Row } from "../../ui";

export default function QuotePage({ params }: PageProps<"/desk/quotes/[id]">) {
  return <Suspense fallback={<Loading />}><Quote params={params} /></Suspense>;
}

async function Quote({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const { data: q, error } = await api.GET("/v1/partner/quotes/{quote_id}", { params: { path: { quote_id: id } } });
  if (!q) return <DeskRefused error={error} />;
  const { data: c } = q.can_book
    ? await api.GET("/v1/partner/customers/{customer_id}", { params: { path: { customer_id: q.customer_id } } })
    : { data: undefined };
  return (
    <div className="flex flex-col gap-6 text-sm">
      <div className="flex items-center gap-4">
        <h1 className="font-mono text-2xl font-semibold">{q.reference}</h1>
        <QuoteBadge status={q.status} />
        <span className="text-lg font-semibold">{money(q.total_amount, q.currency)}</span>
        {q.previous_total_amount != null && (
          <span className="text-xs text-slate-500">was <span className="line-through">{money(q.previous_total_amount, q.currency)}</span></span>
        )}
      </div>
      <dl className="grid max-w-2xl grid-cols-[10rem_1fr] gap-y-1">
        <Row label="Customer"><Link href={`/desk/customers/${q.customer_id}`} className="font-medium text-indigo-600 hover:underline">{q.customer_name}</Link></Row>
        <Row label="Created">{when(q.created_at)} by {q.created_by_name ?? "—"}</Row>
        <Row label="Valid until">{when(q.valid_until)} UTC</Row>
        <Row label="Sent">{q.sent_at ? `${when(q.sent_at)} to ${q.sent_to}` : "Not yet"}</Row>
        <Row label="Price checked">{q.repriced_at ? `${when(q.repriced_at)} UTC` : "When quoted"}</Row>
        <Row label="Note">{q.notes ?? "—"}</Row>
        {q.booking_id && <Row label="Booking"><Link href={`/desk/bookings/${q.booking_id}`} className="font-medium text-indigo-600 hover:underline">View booking</Link></Row>}
      </dl>
      <section className="flex max-w-4xl flex-col gap-3 rounded-lg border p-4">
        {q.offer.journeys.map((j, i) => <JourneyRow key={i} journey={j} />)}
        <div className="text-xs text-slate-500">{q.offer.fare.brand} · {q.offer.fare.refundable ? "refundable" : "non-refundable"} · {q.offer.fare.checked_bags} checked bag</div>
      </section>
      {["open", "sent"].includes(q.status) && (
        <div className="flex flex-wrap items-start gap-6">
          <ActionForm action={sendQuote} className="flex items-center gap-2">
            <input type="hidden" name="quote_id" value={q.id} />
            <input name="email" type="email" placeholder="Customer's email" aria-label="Send to" className={inputClass} />
            <Submit tone="plain">Email quote</Submit>
          </ActionForm>
          <ActionForm action={repriceQuote} className="flex items-center gap-2">
            <input type="hidden" name="quote_id" value={q.id} />
            {q.status === "sent" && (
              <label className="flex items-center gap-1 text-xs text-slate-600">
                <input type="checkbox" name="notify" defaultChecked /> Email the customer if it changed
              </label>
            )}
            <Submit tone="plain">Check price again</Submit>
          </ActionForm>
          <ActionForm action={cancelQuote} className="flex items-center gap-2">
            <input type="hidden" name="quote_id" value={q.id} />
            <Submit tone="plain">Withdraw quote</Submit>
          </ActionForm>
        </div>
      )}
      {q.can_book && c && (
        <section>
          <h2 className="mb-3 font-semibold">Book this quote</h2>
          <p className="mb-3 text-xs text-slate-500">If the original offer has expired, the same flights are searched again and the current price is checked.</p>
          <BookForm quoteId={q.id} customerId={c.id} customerEmail={c.email} total={q.total_amount} currency={q.currency}
                    passengers={q.offer.passengers} travellers={c.travellers} actionKey={newActionKey()} />
        </section>
      )}
    </div>
  );
}
