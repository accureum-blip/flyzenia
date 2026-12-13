import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { JourneyRow } from "@/components/journey";
import { IN_PROGRESS, money, STATUS_LABEL } from "@/lib/format";
import { CancelTrip, RefreshButton, RetryPayment } from "./trip-actions";

export default function TripPage({ params }: PageProps<"/trips/[id]">) {
  return (
    <Suspense fallback={<p className="text-slate-500">Loading booking…</p>}>
      <Trip params={params} />
    </Suspense>
  );
}

async function Trip({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi({ storefront: true });
  const [{ data: b, response }, { data: me }] = await Promise.all([
    api.GET("/v1/bookings/{booking_id}", { params: { path: { booking_id: id } } }),
    api.GET("/v1/me"),
  ]);
  if (response.status === 401) redirect(`/login?next=/trips/${id}`);
  if (!b) return <p>Booking not found. <Link href="/trips" className="text-brand underline">My trips</Link></p>;

  const lastPayment = b.payments.at(-1);
  return (
    <div className="flex flex-col gap-6">
      {me?.is_guest && (
        <p className="rounded-lg bg-brand-soft p-4 text-sm text-slate-700">
          You booked as a guest. Keep reference <strong className="font-mono">{b.reference}</strong>: with your email it finds this booking any time on{" "}
          <Link href="/find-booking" className="text-brand underline">Find my booking</Link>. Or{" "}
          <Link href="/account" className="font-medium text-brand underline">create an account</Link> to keep it with you.
        </p>
      )}
      <section className="flex items-start justify-between card p-6">
        <div>
          <div className="text-sm text-slate-500">Booking reference</div>
          <h1 className="font-mono text-3xl font-semibold">{b.reference}</h1>
          {b.supplier_reference && <div className="text-sm text-slate-500">Airline reference {b.supplier_reference}</div>}
        </div>
        <div className="text-right">
          <div className={`text-lg font-semibold ${b.status === "ticketed" ? "text-green-700" : ""}`}>
            {STATUS_LABEL[b.status] ?? b.status}
          </div>
          <div>{money(b.total_amount, b.currency)}</div>
          {IN_PROGRESS.has(b.status) && <RefreshButton />}
        </div>
      </section>

      {b.status === "payment_failed" && lastPayment?.failure_message && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-700">Payment declined: {lastPayment.failure_message}</p>
      )}
      {b.status === "supplier_failed" && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-700">
          The airline could not confirm this booking ({b.failure_reason}). Your card was not charged.
        </p>
      )}
      {b.can_pay && <RetryPayment bookingId={b.id} actionKey={newActionKey()} />}

      <section className="flex flex-col gap-4 card p-6">
        <h2 className="font-semibold">Itinerary</h2>
        {b.items.map((item) => (
          <JourneyRow key={item.sequence} journey={item} />
        ))}
      </section>

      <section className="card p-6">
        <h2 className="mb-3 font-semibold">Passengers</h2>
        <table className="w-full text-sm">
          <tbody>
            {b.passengers.map((p) => (
              <tr key={p.id} className="border-t">
                <td className="py-2">{p.given_name} {p.family_name} <span className="text-slate-500">({p.passenger_type})</span></td>
                <td className="text-slate-500">{p.document_number_masked ?? ""}</td>
                <td className="text-slate-500">
                  {(b.extras ?? []).filter((x) => x.passenger_id === p.id)
                    .map((x) => `${x.description}${x.quantity > 1 ? ` × ${x.quantity}` : ""}${x.journey_index === 1 ? " (return)" : ""}`)
                    .join(" · ")}
                </td>
                <td className="text-right font-mono">{p.ticket_number ? `e-ticket ${p.ticket_number}` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {b.status === "cancelled" && (
        <section className="card p-6 text-sm">
          <h2 className="mb-2 font-semibold">Cancellation</h2>
          <p>Refund: {b.customer_refund_amount ? money(b.customer_refund_amount, b.currency) : "none"}
            {" "}({b.customer_refund_status.replace("_", " ")})</p>
        </section>
      )}

      <section className="card p-6 text-sm">
        <h2 className="mb-2 font-semibold">History</h2>
        <ol className="flex flex-col gap-1">
          {b.history.map((h, i) => (
            <li key={i} className="text-slate-600">
              {new Date(h.occurred_at).toLocaleString("en-GB", { timeZone: "UTC" })} — {STATUS_LABEL[h.to_status] ?? h.to_status}
              {h.reason ? ` · ${h.reason}` : ""}
            </li>
          ))}
        </ol>
      </section>

      {b.can_cancel && (
        <CancelTrip bookingId={b.id} actionKey={newActionKey()} refundable={Boolean(b.items[0]?.refundable)} />
      )}
    </div>
  );
}
