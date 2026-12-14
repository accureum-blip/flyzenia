"use client";

import { useActionState } from "react";
import { type ContactState, sendMessage } from "./actions";

const input = "w-full rounded-xl border px-3 py-2.5";

export function ContactForm({ name, email }: { name?: string; email?: string }) {
  const [state, action, pending] = useActionState<ContactState, FormData>(sendMessage, {});
  if (state.reference) {
    return (
      <div role="status" className="card flex flex-col items-start gap-2 p-8">
        <span className="grid h-12 w-12 place-items-center rounded-full bg-emerald-100 text-xl text-emerald-700">✓</span>
        <h2 className="text-xl font-semibold text-slate-900">Thank you, we have your message</h2>
        <p className="text-slate-600">Your request number is <strong className="font-mono">{state.reference}</strong>. We have emailed you a copy and will reply within 24 hours.</p>
      </div>
    );
  }
  return (
    <form action={action} className="card grid gap-4 p-6 sm:grid-cols-2 sm:p-8">
      <h2 className="text-xl font-semibold text-slate-900 sm:col-span-2">Send us a message</h2>
      <label className="flex flex-col gap-1 text-sm text-slate-600">Your name
        <input name="name" required minLength={2} maxLength={120} defaultValue={name} autoComplete="name" className={input} />
      </label>
      <label className="flex flex-col gap-1 text-sm text-slate-600">Email
        <input name="email" type="email" required defaultValue={email} autoComplete="email" className={input} />
      </label>
      <label className="flex flex-col gap-1 text-sm text-slate-600">What is it about?
        <select name="category" defaultValue="other" className={input}>
          <option value="other">General question</option>
          <option value="booking_change">Change a booking</option>
          <option value="cancellation_refund">Cancellation or refund</option>
          <option value="ticketing">Tickets and documents</option>
          <option value="payment">Payment</option>
          <option value="account">My account</option>
        </select>
      </label>
      <label className="flex flex-col gap-1 text-sm text-slate-600">Booking reference (if you have one)
        <input name="booking_reference" maxLength={20} placeholder="e.g. FZ4K2M9Q" className={`${input} font-mono uppercase`} />
      </label>
      <label className="flex flex-col gap-1 text-sm text-slate-600 sm:col-span-2">Subject
        <input name="subject" required minLength={3} maxLength={200} className={input} />
      </label>
      <label className="flex flex-col gap-1 text-sm text-slate-600 sm:col-span-2">Message
        <textarea name="message" required minLength={10} maxLength={5000} rows={6} className={input} />
      </label>
      <div className="flex flex-wrap items-center justify-between gap-3 sm:col-span-2">
        <p role="alert" className="text-sm text-red-600">{state.error}</p>
        <button disabled={pending} className="rounded-full bg-brand px-6 py-2.5 font-semibold text-white disabled:opacity-50">
          {pending ? "Sending…" : "Send message"}
        </button>
      </div>
    </form>
  );
}
