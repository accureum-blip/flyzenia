import type { paths } from "@flyzenia/api-client";
import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { money, StatusBadge, when } from "@/lib/format";
import { requireMe } from "@/lib/session";
import { CancelForm } from "./cancel-form";
import { PaymentLinkForm } from "./payment-link-form";
import { AcceptChangeForm, SyncChangesForm } from "./schedule-change-forms";
import { crmHref } from "@/lib/paths";

export default function BookingDetailPage({ params }: PageProps<"/bookings/[id]">) {
  return (
    <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
      <Detail params={params} />
    </Suspense>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (<><dt className="text-slate-500">{label}</dt><dd>{children}</dd></>);
}

async function Detail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const { data: b } = await api.GET("/v1/bookings/{booking_id}", { params: { path: { booking_id: id } } });
  if (!b) return <p>Booking not found or not visible to you. <Link href="/bookings" className="underline">Back</Link></p>;
  const c = b.commercial;
  const me = await requireMe();
  // Agency staff send their own desk bookings' customers a link to pay on the agency's site.
  const deskLink = b.can_pay && b.sales_channel === "white_label" && me.tenant_id === b.tenant_id;
  const paid = b.payments.some((p) => Number(p.captured_amount) > 0);
  return (
    <div className="flex flex-col gap-6 text-sm">
      <div className="flex items-center gap-4">
        <h1 className="font-mono text-2xl font-semibold">{b.reference}</h1>
        <StatusBadge status={b.status} />
        <span className="text-slate-500">{b.sales_channel}</span>
        <span className="ml-auto flex gap-4">
          <a href={crmHref(`/export/v1/bookings/${b.id}/documents/itinerary`)} download className="text-sm font-medium text-indigo-600 hover:underline">E-ticket &amp; itinerary (PDF)</a>
          {paid && <a href={crmHref(`/export/v1/bookings/${b.id}/documents/receipt`)} download className="text-sm font-medium text-indigo-600 hover:underline">Receipt (PDF)</a>}
          <Link href={`/support?booking=${b.reference}`} className="text-sm font-medium text-indigo-600 hover:underline">Raise a support ticket</Link>
        </span>
      </div>
      {deskLink && <PaymentLinkForm tenantId={b.tenant_id} bookingId={b.id} email={b.contact_email} expires={b.offer_expires_at} />}
      <div className="grid gap-6 md:grid-cols-2">
        <dl className="grid grid-cols-[10rem_1fr] gap-y-1">
          <Row label="Total">{money(b.total_amount, b.currency)}</Row>
          {Number(b.promo_discount_amount) > 0 && (
            <Row label="Promotion">-{money(b.promo_discount_amount, b.currency)} <span className="text-slate-500">{b.promotion}</span></Row>
          )}
          {b.deposit && <BalanceRows b={b} />}
          <Row label="API provider">{b.provider_name ?? b.provider_code} <span className="font-mono text-xs text-slate-400">{b.provider_code}</span></Row>
          <Row label="Airline ref">{b.supplier_reference ?? "—"}</Row>
          <Row label="Contact">{b.contact_email} {b.contact_phone}</Row>
          <Row label="Created">{when(b.created_at)}</Row>
          <Row label="Confirmed">{when(b.confirmed_at)}</Row>
          <Row label="Ticketed">{when(b.ticketed_at)}</Row>
          <Row label="Cancelled">{when(b.cancelled_at)} {b.cancellation_reason}</Row>
          <Row label="Failure">{b.failure_reason ?? "—"}</Row>
          <Row label="Supplier refund">{b.supplier_refund_status}</Row>
          <Row label="Customer refund">{b.customer_refund_status} {money(b.customer_refund_amount, b.currency)}</Row>
        </dl>
        {c ? (
          <div>
            <h2 className="mb-2 font-semibold">Commercial snapshot (at booking)</h2>
            <dl className="grid grid-cols-[10rem_1fr] gap-y-1">
              <Row label="Supplier amount">{money(c.supplier_amount, c.supplier_currency)}</Row>
              <Row label="FX rate">{c.fx_rate}</Row>
              <Row label="Base (converted)">{money(c.base_amount, b.currency)}</Row>
              <Row label="Markup">{money(c.markup_amount, b.currency)}</Row>
              <Row label="Fees">{money(c.fees_amount, b.currency)}</Row>
              <Row label="Total">{money(c.total_amount, b.currency)}</Row>
            </dl>
            <ul className="mt-2 text-xs text-slate-500">
              {c.applied_rules.map((r, i) => <li key={i}>{String(r.kind)}: {String(r.name)} → {String(r.amount)}</li>)}
            </ul>
          </div>
        ) : <p className="text-slate-500">Commercial details require pricing.read.</p>}
      </div>

      <section>
        <h2 className="mb-2 font-semibold">{b.product === "flight" ? "Itinerary" : `Booked ${b.product}`}</h2>
        {b.items.map((i) => i.stay ? (
          <div key={i.sequence}>
            <div className="font-medium">{i.stay.name}</div>
            <div className="text-slate-600">{i.stay.category} · {i.stay.location_name}{i.stay.end_location ? ` → ${i.stay.end_location}` : ""} · {when(i.departure_at)} → {when(i.arrival_at)}</div>
            <div className="text-xs text-slate-500">
              {Object.entries(i.stay.facts ?? {}).map(([k, v]) => `${k.replace("_", " ")}: ${String(v)}`).join(" · ")}
            </div>
            {i.stay.cancellation_policy && <div className="text-xs text-slate-500">{i.stay.cancellation_policy}</div>}
          </div>
        ) : (
          <div key={i.sequence}>{i.origin}→{i.destination} · {when(i.departure_at)} → {when(i.arrival_at)} ·{" "}
            {i.segments.map((s) => s.flight_number).join(", ")} · {i.fare_brand}</div>
        ))}
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Passengers</h2>
        {b.passengers.map((p) => (
          <div key={p.id}>{p.given_name} {p.family_name} ({p.passenger_type}) {p.document_number_masked ?? ""} {p.ticket_number ?? ""}</div>
        ))}
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Schedule changes</h2>
        {(b.schedule_changes ?? []).length === 0 && <p className="text-sm text-slate-500">None reported by the airline.</p>}
        {(b.schedule_changes ?? []).map((c) => (
          <div key={c.id} className={`mb-3 rounded-lg border p-3 text-sm ${c.status === "pending" ? "border-amber-300 bg-amber-50" : ""}`}>
            <div className="mb-1 font-medium">{c.status} · detected {when(c.detected_at)}{c.resolved_at ? ` · resolved ${when(c.resolved_at)}` : ""}</div>
            {c.removed.map((j, i) => (
              <div key={`r${i}`} className="text-slate-500 line-through">Was: {j.origin}→{j.destination} {j.segments.map((s) => s.flight_number).join(", ")} · {when(j.departure_at)} → {when(j.arrival_at)}</div>
            ))}
            {c.added.map((j, i) => (
              <div key={`a${i}`}>Now: {j.origin}→{j.destination} {j.segments.map((s) => s.flight_number).join(", ")} · {when(j.departure_at)} → {when(j.arrival_at)}</div>
            ))}
            {c.can_accept && <div className="mt-2"><AcceptChangeForm bookingId={b.id} changeId={c.id} /></div>}
          </div>
        ))}
        {b.supplier_reference && <SyncChangesForm bookingId={b.id} />}
      </section>
      {(b.extras ?? []).length > 0 && (
        <section>
          <h2 className="mb-2 font-semibold">Seats and bags</h2>
          {(b.extras ?? []).map((x, i) => {
            const p = b.passengers.find((q) => q.id === x.passenger_id);
            const item = x.journey_index === null ? "all flights" : b.items[x.journey_index]
              ? `${b.items[x.journey_index].origin}→${b.items[x.journey_index].destination}` : "";
            return (
              <div key={i}>{p ? `${p.given_name} ${p.family_name}` : "—"} · {x.description}{x.quantity > 1 ? ` × ${x.quantity}` : ""}
                {" "}· {item} · {money(x.amount, x.currency)}</div>
            );
          })}
        </section>
      )}
      <section>
        <h2 className="mb-2 font-semibold">Payments</h2>
        {b.payments.map((p) => (
          <div key={p.id}>{p.method}{p.purpose && p.purpose !== "full" ? ` (${p.purpose})` : ""} · {p.status} · {money(p.amount, p.currency)} captured {money(p.captured_amount, p.currency)}
            {" "}refunded {money(p.refunded_amount, p.currency)} {p.failure_code ?? ""}</div>
        ))}
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Status history</h2>
        {b.history.map((h, i) => <div key={i}>{when(h.occurred_at)} · {h.from_status ?? "∅"} → {h.to_status} · {h.reason}</div>)}
      </section>
      {b.can_cancel && <CancelForm bookingId={b.id} actionKey={newActionKey()} />}
    </div>
  );
}

type Booking = NonNullable<paths["/v1/bookings/{booking_id}"]["get"]["responses"]["200"]["content"]["application/json"]>;

function BalanceRows({ b }: { b: Booking }) {
  const d = b.deposit!;
  return (
    <>
      <Row label="Deposit">{money(d.amount, b.currency)}</Row>
      <Row label="Balance">
        {money(d.balance_amount, b.currency)}{" "}
        {d.balance_paid_at ? `paid ${when(d.balance_paid_at)}` : (
          <span className={d.overdue ? "font-semibold text-red-700" : "text-amber-700"}>
            {d.overdue ? "OVERDUE since" : "due by"} {when(d.balance_due_at)}
          </span>
        )}
      </Row>
    </>
  );
}
