"use client";

import { useActionState } from "react";
import { bookAndPay, type BookState } from "./actions";

interface Props {
  offerId: string;
  total: string;
  currency: string;
  passengers: Record<string, number>;
  email: string;
  actionKey: string;
}

const input = "rounded border px-3 py-2 w-full";

export function BookingForm({ offerId, total, currency, passengers, email, actionKey }: Props) {
  const [state, action, pending] = useActionState<BookState, FormData>(bookAndPay, {});
  const list = (["adult", "child", "infant"] as const).flatMap((t) => Array(passengers[t] ?? 0).fill(t) as string[]);
  const expected = state.newTotal ?? total;
  const fmt = (v: string) => new Intl.NumberFormat("en", { style: "currency", currency }).format(Number(v));

  return (
    <form action={action} className="flex flex-col gap-6">
      <input type="hidden" name="offer_id" value={offerId} />
      <input type="hidden" name="action_key" value={actionKey} />
      <input type="hidden" name="expected_total" value={expected} />
      <input type="hidden" name="passenger_count" value={list.length} />

      {list.map((type, i) => (
        <fieldset key={i} className="grid gap-3 rounded-xl border bg-white p-5 md:grid-cols-4">
          <legend className="px-1 text-sm font-semibold capitalize">Passenger {i + 1} · {type}</legend>
          <input type="hidden" name={`p${i}_passenger_type`} value={type} />
          <select name={`p${i}_title`} className={input} aria-label="Title" defaultValue="">
            <option value="">Title</option><option value="mr">Mr</option><option value="ms">Ms</option>
            <option value="mrs">Mrs</option><option value="mx">Mx</option><option value="dr">Dr</option>
          </select>
          <input name={`p${i}_given_name`} required placeholder="Given names (as on passport)" className={input} />
          <input name={`p${i}_family_name`} required placeholder="Family name" className={input} />
          <select name={`p${i}_gender`} className={input} aria-label="Gender" defaultValue="unspecified">
            <option value="unspecified">Gender</option><option value="female">Female</option><option value="male">Male</option>
          </select>
          <label className="text-xs text-gray-500">Date of birth
            <input name={`p${i}_date_of_birth`} type="date" required={type !== "adult"} className={input} />
          </label>
          <label className="text-xs text-gray-500">Passport number
            <input name={`p${i}_document_number`} placeholder="Optional" className={input} />
          </label>
          <label className="text-xs text-gray-500">Passport expiry
            <input name={`p${i}_document_expiry`} type="date" className={input} />
          </label>
          <label className="text-xs text-gray-500">Nationality (2 letters)
            <input name={`p${i}_nationality`} maxLength={2} placeholder="GB" className={`${input} uppercase`} />
          </label>
        </fieldset>
      ))}

      <fieldset className="grid gap-3 rounded-xl border bg-white p-5 md:grid-cols-2">
        <legend className="px-1 text-sm font-semibold">Contact</legend>
        <input name="email" type="email" required defaultValue={email} className={input} />
        <input name="phone" type="tel" placeholder="Phone (optional)" className={input} />
      </fieldset>

      <fieldset className="grid gap-3 rounded-xl border bg-white p-5">
        <legend className="px-1 text-sm font-semibold">Payment</legend>
        <select name="payment_token" className={input} defaultValue="tok_visa" aria-label="Test card">
          <option value="tok_visa">Test card — approved (tok_visa)</option>
          <option value="tok_decline">Test card — declined (tok_decline)</option>
          <option value="tok_insufficient_funds">Test card — insufficient funds</option>
        </select>
        <p className="text-xs text-gray-500">Development payment gateway. No real card is charged.</p>
      </fieldset>

      {state.error && <p role="alert" className="text-red-600">{state.error}</p>}
      <button disabled={pending} className="self-end rounded bg-sky-700 px-6 py-3 font-medium text-white disabled:opacity-50">
        {pending ? "Booking…" : state.newTotal ? `Accept ${fmt(expected)} and pay` : `Pay ${fmt(expected)}`}
      </button>
    </form>
  );
}
