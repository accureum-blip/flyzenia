import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { JourneyRow } from "@/components/journey";
import { day, IN_PROGRESS, money, STATUS_LABEL } from "@/lib/format";
import { RefreshButton } from "../../trips/[id]/trip-actions";
import { PayForm } from "./pay-form";

/** A booking the agency made for the customer, opened from the payment link in their email. */
export default function PayPage({ params }: PageProps<"/pay/[token]">) {
  return (
    <Suspense fallback={<p className="text-slate-500">Loading booking…</p>}>
      <Pay params={params} />
    </Suspense>
  );
}

async function Pay({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const api = await serverApi({ storefront: true });
  const { data: b } = await api.GET("/v1/pay/{token}", { params: { path: { token } } });
  if (!b) {
    return (
      <section className="card flex flex-col gap-2 p-6">
        <h1 className="text-xl font-semibold">This payment link has expired</h1>
        <p className="text-slate-600">Prices are only held for a short time. Please contact us and we will book again for you.</p>
      </section>
    );
  }
  const total = money(b.total_amount, b.currency);
  const last = b.payments.at(-1);
  const flight = b.product === "flight";
  // Cruises booked on a deposit: the card pays the deposit now, the balance later.
  const dueNow = b.deposit ? money(b.deposit.amount, b.currency) : total;
  const documents = flight ? "tickets" : "vouchers";
  return (
    <div className="flex flex-col gap-6">
      <section className="card flex items-start justify-between p-6">
        <div>
          <div className="text-sm text-slate-500">Booking reference</div>
          <h1 className="font-mono text-3xl font-semibold">{b.reference}</h1>
          {b.customer_name && <div className="text-sm text-slate-500">For {b.customer_name}</div>}
        </div>
        <div className="text-right">
          <div className="text-lg font-semibold">{STATUS_LABEL[b.status] ?? b.status}</div>
          <div>{total}</div>
          {IN_PROGRESS.has(b.status) && <RefreshButton />}
        </div>
      </section>
      <section className="card flex flex-col gap-3 p-6">
        {b.items.map((i) => i.stay ? (
          <div key={i.sequence} className="flex flex-col gap-1">
            <h2 className="text-lg font-semibold">{i.stay.name}</h2>
            <p className="text-sm text-slate-600">
              {i.stay.category} · {i.stay.location_name}{i.stay.end_location ? ` → return at ${i.stay.end_location}` : ""}
            </p>
            {i.departure_at && i.arrival_at && <p className="text-sm text-slate-600">{day(i.departure_at)} → {day(i.arrival_at)}</p>}
            {i.stay.cancellation_policy && <p className="text-xs text-slate-500">{i.stay.cancellation_policy}</p>}
          </div>
        ) : (
          <JourneyRow key={i.sequence} journey={{ origin: i.origin ?? "", destination: i.destination ?? "",
            departure_at: i.departure_at ?? "", arrival_at: i.arrival_at ?? "", segments: i.segments }} />
        ))}
        <ul className="text-sm text-slate-600">
          {b.passengers.map((p) => <li key={p.id}>{p.given_name} {p.family_name} ({p.passenger_type})</li>)}
        </ul>
      </section>
      {b.status === "payment_failed" && last?.failure_message && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-700">Payment declined: {last.failure_message}</p>
      )}
      {b.can_pay ? (
        <section className="card flex flex-col gap-3 p-6">
          <h2 className="text-lg font-semibold">Pay by card</h2>
          {b.deposit ? (
            <p className="text-sm text-slate-600">
              Pay the deposit of {dueNow} now to confirm the booking. The balance of {money(b.deposit.balance_amount, b.currency)} is
              due by {day(b.deposit.balance_due_at)}; we will remind you.
            </p>
          ) : (
            <p className="text-sm text-slate-600">Your {documents} are issued as soon as the payment goes through, and emailed to {b.contact_email}.</p>
          )}
          <PayForm token={token} total={dueNow} />
        </section>
      ) : b.status === "ticketed" || b.status === "confirmed" ? (
        <p className="rounded-lg bg-green-50 p-4 text-green-800">
          Paid, thank you. {b.deposit && !b.deposit.balance_paid_at ? "Your booking is confirmed; we will remind you about the balance." : `Your ${flight ? "e-tickets" : "vouchers"} are emailed to ${b.contact_email}.`} Find this booking any time on{" "}
          <Link href="/find-booking" className="underline">Find my booking</Link>.
        </p>
      ) : !IN_PROGRESS.has(b.status) && (
        <p className="rounded-lg bg-slate-50 p-4 text-slate-700">This booking can no longer be paid. Please contact us.</p>
      )}
    </div>
  );
}
