"use client";

import { useActionState } from "react";
import { money, STATUS_LABEL } from "@/lib/format";
import { findBooking, type FindState } from "./actions";

const input = "rounded-lg border px-3 py-2 w-full";
const when = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", { timeZone: "UTC", dateStyle: "medium", timeStyle: "short" });

export function FindBookingForm() {
  const [state, action, pending] = useActionState<FindState, FormData>(findBooking, {});
  const b = state.booking;
  return (
    <>
      <form action={action} className="grid gap-3 card p-5 md:grid-cols-[1fr_1.5fr_auto] md:items-end">
        <label className="text-sm text-slate-600">Booking reference
          <input name="reference" required minLength={8} maxLength={8} placeholder="FZ7K2M9Q" autoComplete="off"
                 className={`${input} font-mono uppercase`} />
        </label>
        <label className="text-sm text-slate-600">Email used when booking
          <input name="email" type="email" required autoComplete="email" className={input} />
        </label>
        <button disabled={pending} className="rounded-lg bg-brand px-5 py-2.5 font-medium text-white disabled:opacity-50">
          {pending ? "Looking…" : "Find booking"}
        </button>
        {state.error && <p role="alert" className="text-sm text-red-600 md:col-span-3">{state.error}</p>}
      </form>

      {b && (
        <section className="flex flex-col gap-4 card p-6" aria-live="polite">
          <div className="flex items-start justify-between gap-4">
            <div>
              <div className="text-sm text-slate-500">Booking reference</div>
              <div className="font-mono text-2xl font-semibold">{b.reference}</div>
              {b.supplier_reference && <div className="text-sm text-slate-500">Airline reference {b.supplier_reference}</div>}
            </div>
            <div className="text-right">
              <div className={`font-semibold ${b.status === "ticketed" ? "text-green-700" : ""}`}>{STATUS_LABEL[b.status] ?? b.status}</div>
              <div>{money(b.total_amount, b.currency)}</div>
            </div>
          </div>
          <ul className="flex flex-col gap-2 border-t pt-3 text-sm">
            {b.items.map((it) => (
              <li key={it.sequence} className="flex flex-wrap justify-between gap-2">
                <span className="font-medium">{it.stay ? `${it.stay.name} (${it.origin})` : `${it.origin} → ${it.destination}`}</span>
                {it.departure_at && <span className="text-slate-500">Departs {when(it.departure_at)} (UTC)</span>}
              </li>
            ))}
          </ul>
          <ul className="flex flex-col gap-1 border-t pt-3 text-sm">
            {b.passengers.map((p) => (
              <li key={p.id} className="flex justify-between">
                <span>{p.given_name} {p.family_name}</span>
                <span className="font-mono text-slate-500">{p.ticket_number ? `Ticket ${p.ticket_number}` : ""}</span>
              </li>
            ))}
          </ul>
          <p className="border-t pt-3 text-xs text-slate-500">
            To change or cancel this booking, contact us quoting the reference above.
          </p>
        </section>
      )}
    </>
  );
}
