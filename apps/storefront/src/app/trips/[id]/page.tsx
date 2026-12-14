import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { JourneyRow } from "@/components/journey";
import { AccountShell } from "@/components/account-shell";
import { day, IN_PROGRESS, money, STATUS_LABEL } from "@/lib/format";
import { currentTenant } from "@/lib/tenant";
import { PRODUCT_LABEL, statusTone } from "@/lib/trips";
import { PrintButton } from "./print-button";
import { AcceptChange, CancelTrip, PayBalance, RefreshButton, RetryPayment } from "./trip-actions";

export default function TripPage({ params }: PageProps<"/trips/[id]">) {
  return (
    <Suspense fallback={<p className="text-slate-500">Loading booking…</p>}>
      <TripInShell params={params} />
    </Suspense>
  );
}

async function TripInShell({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <AccountShell active="/trips" next={`/trips/${id}`}>
      <Link href="/trips" className="text-sm text-slate-500 hover:text-brand print:hidden">← My trips</Link>
      <Trip params={params} />
    </AccountShell>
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
  const flight = b.product === "flight";
  const tenant = await currentTenant();
  const first = b.items[0];
  const last = b.items.at(-1);
  const route = first?.stay ? first.stay.name
    : first?.origin ? `${first.origin} → ${first.destination}${b.items.length > 1 ? " · return" : ""}` : b.reference;
  const live = ["confirmed", "ticketed", "cancel_requested", "cancelled"].includes(b.status);
  const ticket = live && !(b.deposit && !b.deposit.balance_paid_at);
  const paid = live && b.payments.some((p) => Number(p.captured_amount) > 0);
  const docs = ticket || paid;
  return (
    <div className="flex flex-col gap-6">
      {me?.is_guest && (
        <p className="rounded-lg bg-brand-soft p-4 text-sm text-slate-700">
          You booked as a guest. Keep reference <strong className="font-mono">{b.reference}</strong>: with your email it finds this booking any time on{" "}
          <Link href="/find-booking" className="text-brand underline">Find my booking</Link>. Or{" "}
          <Link href="/account" className="font-medium text-brand underline">create an account</Link> to keep it with you.
        </p>
      )}
      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-start justify-between gap-4 bg-[linear-gradient(135deg,var(--brand),var(--brand-deep))] p-6 text-white">
          <div>
            <div className="text-xs font-semibold uppercase tracking-widest opacity-70">{tenant?.branding.display_name ?? "Booking"} · {PRODUCT_LABEL[b.product] ?? b.product}</div>
            <h1 className="mt-1 text-2xl font-semibold sm:text-3xl">{route}</h1>
            {first?.departure_at && (
              <div className="opacity-80">
                {day(first.departure_at)}{last?.arrival_at ? ` – ${day(last.arrival_at)}` : ""}
                {" · "}{b.passengers.length} {flight ? (b.passengers.length === 1 ? "passenger" : "passengers") : (b.passengers.length === 1 ? "guest" : "guests")}
              </div>
            )}
          </div>
          <div className="text-right">
            <span className={`rounded-full px-3 py-1 text-sm font-semibold ${statusTone(b.status)}`}>{STATUS_LABEL[b.status] ?? b.status}</span>
            <div className="mt-2 text-2xl font-semibold">{money(b.total_amount, b.currency)}</div>
            {Number(b.promo_discount_amount) > 0 && (
              <div className="text-sm opacity-90">You saved {money(b.promo_discount_amount, b.currency)}{b.promotion ? ` with ${b.promotion}` : ""}</div>
            )}
            {b.deposit && !b.deposit.balance_paid_at && b.status === "confirmed" && (
              <div className={`text-sm ${b.deposit.overdue ? "font-semibold text-red-200" : "opacity-80"}`}>
                {b.deposit.overdue ? "Balance overdue" : `Balance due ${day(b.deposit.balance_due_at)}`}
              </div>
            )}
          </div>
        </div>
        <div className="grid gap-4 border-t-2 border-dashed border-slate-200 p-6 sm:grid-cols-3">
          <div>
            <div className="text-xs font-semibold uppercase tracking-widest text-slate-400">Booking reference</div>
            <div className="font-mono text-2xl font-semibold tracking-wider text-slate-900">{b.reference}</div>
          </div>
          <div>
            <div className="text-xs font-semibold uppercase tracking-widest text-slate-400">{flight ? "Airline PNR" : "Supplier confirmation"}</div>
            <div className="font-mono text-2xl font-semibold tracking-wider text-slate-900">{b.supplier_reference ?? "—"}</div>
            {flight && b.supplier_reference && <div className="text-xs text-slate-500">Use it on the airline&apos;s website to check in.</div>}
          </div>
          <div>
            <div className="text-xs font-semibold uppercase tracking-widest text-slate-400">Booked</div>
            <div className="font-semibold text-slate-900">{new Date(b.created_at).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" })}</div>
            <div className="text-xs text-slate-500">{b.contact_email}</div>
          </div>
        </div>
        {(docs || (IN_PROGRESS.has(b.status) && !b.can_pay_balance)) && (
          <div className="flex flex-wrap items-center gap-3 border-t bg-slate-50 px-6 py-4 print:hidden">
            {ticket && (
              <a href={`/trips/${b.id}/documents/itinerary`} download
                 className="inline-flex items-center gap-2 rounded-full bg-brand px-4 py-2 text-sm font-semibold text-white">
                ↓ {flight ? "Download e-ticket" : "Download voucher"}
              </a>
            )}
            {paid && (
              <a href={`/trips/${b.id}/documents/receipt`} download
                 className="inline-flex items-center gap-2 rounded-full border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-50">
                ↓ Receipt / invoice
              </a>
            )}
            {docs && <PrintButton label={flight ? "Print ticket" : "Print"} />}
            <Link href="/contact" className="text-sm font-medium text-slate-600 hover:text-brand">Need help?</Link>
            {IN_PROGRESS.has(b.status) && !b.can_pay_balance && <span className="ml-auto"><RefreshButton /></span>}
          </div>
        )}
      </section>

      {b.status === "payment_failed" && lastPayment?.failure_message && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-700">Payment declined: {lastPayment.failure_message}</p>
      )}
      {b.status === "supplier_failed" && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-700">
          The {flight ? "airline" : "supplier"} could not confirm this booking ({b.failure_reason}). Your card was not charged.
        </p>
      )}
      {b.can_pay && <RetryPayment bookingId={b.id} actionKey={newActionKey()} />}
      {b.deposit && b.status !== "cancelled" && (
        <section className={`flex flex-col gap-3 rounded-2xl border p-6 ${b.deposit.overdue ? "border-red-300 bg-red-50" : "border-brand/30 bg-brand-soft"}`}>
          <div className="flex flex-wrap justify-between gap-2 text-sm">
            <span>Deposit {money(b.deposit.amount, b.currency)}{b.can_pay ? " due now" : " paid"}</span>
            <span>
              Balance <strong>{money(b.deposit.balance_amount, b.currency)}</strong>{" "}
              {b.deposit.balance_paid_at ? `paid on ${day(b.deposit.balance_paid_at)}` : `due by ${day(b.deposit.balance_due_at)}`}
            </span>
          </div>
          {b.deposit.overdue && (
            <p role="alert" className="text-sm text-red-700">
              The balance is overdue. Please pay it now: the cruise line may cancel the booking and keep the deposit.
            </p>
          )}
          {b.can_pay_balance && (
            <PayBalance bookingId={b.id} actionKey={newActionKey()}
                        label={`Pay balance ${money(b.deposit.balance_amount, b.currency)}`} />
          )}
          {!b.deposit.balance_paid_at && b.status === "confirmed" && (
            <p className="text-xs text-slate-500">Your cabin is confirmed. Vouchers are issued once the balance is paid.</p>
          )}
        </section>
      )}

      {(b.schedule_changes ?? []).filter((c) => c.status === "pending" && b.status !== "cancelled").map((c) => (
        <section key={c.id} role="alert" className="flex flex-col gap-4 rounded-2xl border border-amber-300 bg-amber-50 p-6">
          <div>
            <h2 className="text-lg font-semibold text-amber-900">The airline changed your flights</h2>
            <p className="text-sm text-amber-900">
              Please accept the new times, or cancel the booking if they no longer work for you. Times are local to each airport.
            </p>
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            <div className="flex flex-col gap-3 rounded-xl bg-white/70 p-4">
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Was</div>
              {c.removed.map((j, i) => <div key={i} className="opacity-60 line-through decoration-slate-400"><JourneyRow journey={j} /></div>)}
            </div>
            <div className="flex flex-col gap-3 rounded-xl bg-white p-4">
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Now</div>
              {c.added.map((j, i) => <JourneyRow key={i} journey={j} />)}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {c.can_accept
              ? <AcceptChange bookingId={b.id} changeId={c.id} />
              : <p className="text-sm text-amber-900">This change can&apos;t be accepted online. Please contact us.</p>}
            {b.can_cancel && <CancelTrip bookingId={b.id} actionKey={newActionKey()} refundable={true} />}
          </div>
        </section>
      ))}
      {(b.schedule_changes ?? []).filter((c) => c.status === "accepted").slice(0, 1).map((c) => (
        <p key={c.id} className="rounded-lg bg-slate-50 p-3 text-sm text-slate-600">
          The airline changed this itinerary; the new times were accepted{c.resolved_at ? ` on ${day(c.resolved_at)}` : ""}. The itinerary below is up to date.
        </p>
      ))}

      <section className="flex flex-col gap-4 card p-6">
        <h2 className="font-semibold">{flight ? "Itinerary" : "Your booking"}</h2>
        {b.items.map((item) => item.stay ? (
          <div key={item.sequence} className="flex flex-col gap-1 text-sm">
            <div className="text-lg font-semibold text-slate-900">{item.stay.name}</div>
            <div className="text-slate-600">
              {item.stay.category} · {item.stay.location_name}{item.stay.end_location ? ` → return at ${item.stay.end_location}` : ""}
            </div>
            <div className="text-slate-600">
              {item.departure_at && day(item.departure_at)} – {item.arrival_at && day(item.arrival_at)}
            </div>
            {Object.entries(item.stay.facts ?? {}).map(([k, v]) => (
              <div key={k} className="text-slate-500">{k.replace("_", " ")}: {String(v)}</div>
            ))}
            {item.stay.cancellation_policy && <div className="text-slate-500">{item.stay.cancellation_policy}</div>}
          </div>
        ) : (
          <JourneyRow key={item.sequence} journey={item} />
        ))}
      </section>

      <section className="card p-6">
        <h2 className="mb-3 font-semibold">{flight ? "Passengers" : "Guests"}</h2>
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
                <td className="text-right font-mono">{p.ticket_number ? `${flight ? "e-ticket" : "voucher"} ${p.ticket_number}` : "—"}</td>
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

      <section className="card p-6 text-sm print:hidden">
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
        <div className="print:hidden"><CancelTrip bookingId={b.id} actionKey={newActionKey()} refundable={Boolean(b.items[0]?.refundable)}
                    warning={b.deposit && !b.deposit.balance_paid_at
                      ? `Cancel this cruise? The deposit of ${money(b.deposit.amount, b.currency)} is not refunded.` : undefined} /></div>
      )}
    </div>
  );
}
