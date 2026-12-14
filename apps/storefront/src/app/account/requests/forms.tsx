"use client";

import { useActionState, useRef } from "react";
import { openRequest, reply, type RequestState } from "./actions";

const input = "w-full rounded-xl border px-3 py-2.5";

export function NewRequestForm({ bookings }: { bookings: { reference: string; label: string }[] }) {
  const [state, action, pending] = useActionState<RequestState, FormData>(openRequest, {});
  return (
    <form action={action} className="card grid gap-4 p-6 sm:grid-cols-2">
      <h2 className="text-lg font-semibold text-slate-900 sm:col-span-2">Ask for help</h2>
      <label className="flex flex-col gap-1 text-sm text-slate-600">Booking
        <select name="booking_reference" defaultValue="" className={input}>
          <option value="">Not about a booking</option>
          {bookings.map((b) => <option key={b.reference} value={b.reference}>{b.reference} · {b.label}</option>)}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-sm text-slate-600">Topic
        <select name="category" defaultValue="other" className={input}>
          <option value="other">General question</option>
          <option value="booking_change">Change a booking (name, date)</option>
          <option value="cancellation_refund">Cancellation or refund</option>
          <option value="ticketing">Tickets and documents</option>
          <option value="payment">Payment</option>
          <option value="account">My account</option>
        </select>
      </label>
      <label className="flex flex-col gap-1 text-sm text-slate-600 sm:col-span-2">Subject
        <input name="subject" required minLength={3} maxLength={200} className={input} />
      </label>
      <label className="flex flex-col gap-1 text-sm text-slate-600 sm:col-span-2">Message
        <textarea name="message" required rows={5} maxLength={20000} className={input} />
      </label>
      <div className="flex items-center justify-between gap-3 sm:col-span-2">
        <p role="alert" className="text-sm text-red-600">{state.error}</p>
        <button disabled={pending} className="rounded-full bg-brand px-6 py-2.5 font-semibold text-white disabled:opacity-50">Send</button>
      </div>
    </form>
  );
}

export function ReplyForm({ ticketId }: { ticketId: string }) {
  const ref = useRef<HTMLFormElement>(null);
  const [state, action, pending] = useActionState<RequestState, FormData>(async (s, f) => {
    const r = await reply(s, f);
    if (!r.error) ref.current?.reset();
    return r;
  }, {});
  return (
    <form ref={ref} action={action} className="card flex flex-col gap-3 p-5">
      <input type="hidden" name="ticket_id" value={ticketId} />
      <textarea name="body" required rows={4} maxLength={20000} placeholder="Write a reply…" className={input} />
      <div className="flex items-center justify-between gap-3">
        <p role="alert" className="text-sm text-red-600">{state.error}</p>
        <button disabled={pending} className="rounded-full bg-brand px-6 py-2.5 font-semibold text-white disabled:opacity-50">Send reply</button>
      </div>
    </form>
  );
}
