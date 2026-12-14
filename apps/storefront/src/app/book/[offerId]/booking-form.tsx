"use client";

import Link from "next/link";
import { useActionState, useState } from "react";
import { PromoCode } from "@/components/promo-code";
import { cents, type Promo } from "@/lib/promo";
import { bookAndPay, type BookState } from "./actions";
import { type Extras, ExtrasPicker, type Selection, type Slot, selectionTotal } from "./extras-picker";

interface Props {
  offerId: string;
  total: string;
  currency: string;
  passengers: Record<string, number>;
  email: string;
  actionKey: string;
  saved: { id: string; label: string }[];
  guest: boolean;
  extras: Extras | null;
  journeys: number;
  /** The automatic offer the trip gets, if any. */
  promo: Promo;
}

const input = "rounded-lg border px-3 py-2 w-full";

export function BookingForm({ offerId, total, currency, passengers, email, actionKey, saved, guest, extras, journeys, promo: initialPromo }: Props) {
  const [state, action, pending] = useActionState<BookState, FormData>(bookAndPay, {});
  const [promo, setPromo] = useState<Promo>(initialPromo);
  // Which saved traveller fills each passenger slot ("" = typed in by hand).
  const [chosen, setChosen] = useState<Record<number, string>>({});
  const list = (["adult", "child", "infant"] as const).flatMap((t) => Array(passengers[t] ?? 0).fill(t) as string[]);
  const [selection, setSelection] = useState<Selection>({});
  const slots: Slot[] = [];
  const seen: Record<string, number> = {};
  list.forEach((type, index) => {
    seen[type] = (seen[type] ?? 0) + 1;
    slots.push({ index, type, number: seen[type], label: `Passenger ${index + 1} (${type})` });
  });
  // The fare total, possibly re-quoted by the airline (state.newTotal), plus the extras chosen now.
  const fare = Number(state.newTotal ?? total);
  const extrasTotal = extras ? selectionTotal(extras, selection) : 0;
  // A new price comes with the discount at that price, for the code then in use.
  const discount = state.newTotal && state.promoFor === (promo.code ?? "") ? (state.discount ?? "0") : promo.discount;
  const expected = ((cents(fare, extrasTotal) - cents(discount)) / 100).toFixed(2);
  const chosenExtras = Object.entries(selection).map(([service_id, quantity]) => ({ service_id, quantity }));
  const fmt = (v: string) => new Intl.NumberFormat("en", { style: "currency", currency }).format(Number(v));

  return (
    <form action={action} className="flex flex-col gap-6">
      <input type="hidden" name="offer_id" value={offerId} />
      <input type="hidden" name="action_key" value={actionKey} />
      <input type="hidden" name="expected_total" value={expected} />
      <input type="hidden" name="passenger_count" value={list.length} />
      <input type="hidden" name="extras" value={JSON.stringify(chosenExtras)} />
      <input type="hidden" name="extras_total" value={extrasTotal.toFixed(2)} />
      <input type="hidden" name="promo_code" value={promo.code ?? ""} />

      {list.map((type, i) => {
        const pick = chosen[i] ?? "";
        const takenElsewhere = new Set(Object.entries(chosen).filter(([k, v]) => Number(k) !== i && v).map(([, v]) => v));
        return (
          <fieldset key={i} className="grid gap-3 card p-5 md:grid-cols-4">
            <legend className="px-1 text-sm font-semibold capitalize">Passenger {i + 1} · {type}</legend>
            <input type="hidden" name={`p${i}_passenger_type`} value={type} />
            {saved.length > 0 && (
              <label className="text-xs text-slate-500 md:col-span-4">Saved traveller
                <select name={`p${i}_traveller_id`} value={pick} className={input}
                        onChange={(e) => setChosen((c) => ({ ...c, [i]: e.target.value }))}>
                  <option value="">Someone new: enter their details</option>
                  {saved.map((t) => (
                    <option key={t.id} value={t.id} disabled={takenElsewhere.has(t.id)}>{t.label}</option>
                  ))}
                </select>
              </label>
            )}
            {pick ? (
              <p className="text-sm text-slate-500 md:col-span-4">
                Their saved name, date of birth and passport are used. <Link href="/travellers" className="text-brand underline">Manage travellers</Link>
              </p>
            ) : (
              <>
                <select name={`p${i}_title`} className={input} aria-label="Title" defaultValue="">
                  <option value="">Title</option><option value="mr">Mr</option><option value="ms">Ms</option>
                  <option value="mrs">Mrs</option><option value="mx">Mx</option><option value="dr">Dr</option>
                </select>
                <input name={`p${i}_given_name`} required placeholder="Given names (as on passport)" className={input} />
                <input name={`p${i}_family_name`} required placeholder="Family name" className={input} />
                <select name={`p${i}_gender`} className={input} aria-label="Gender" defaultValue="unspecified">
                  <option value="unspecified">Gender</option><option value="female">Female</option><option value="male">Male</option>
                </select>
                <label className="text-xs text-slate-500">Date of birth
                  <input name={`p${i}_date_of_birth`} type="date" required={type !== "adult"} className={input} />
                </label>
                <label className="text-xs text-slate-500">Passport number
                  <input name={`p${i}_document_number`} placeholder="Optional" className={input} />
                </label>
                <label className="text-xs text-slate-500">Passport expiry
                  <input name={`p${i}_document_expiry`} type="date" className={input} />
                </label>
                <label className="text-xs text-slate-500">Nationality (2 letters)
                  <input name={`p${i}_nationality`} maxLength={2} placeholder="GB" className={`${input} uppercase`} />
                </label>
              </>
            )}
          </fieldset>
        );
      })}

      {!guest && list.some((_, i) => !chosen[i]) && (
        <label className="-mt-3 flex items-center gap-2 px-1 text-sm text-slate-600">
          <input type="checkbox" name="save_travellers" defaultChecked /> Save new travellers to my account for next time
        </label>
      )}

      {extras && <ExtrasPicker extras={extras} slots={slots} journeys={journeys} selection={selection} onChange={setSelection} />}

      <fieldset className="grid gap-3 card p-5 md:grid-cols-2">
        <legend className="px-1 text-sm font-semibold">Contact</legend>
        <input name="email" type="email" required defaultValue={email} placeholder="Email for your confirmation" className={input} />
        <input name="phone" type="tel" placeholder="Phone (optional)" className={input} />
      </fieldset>

      <PromoCode offerId={offerId} product="flight" currency={currency} promo={promo} onChange={setPromo} />

      <fieldset className="grid gap-3 card p-5">
        <legend className="px-1 text-sm font-semibold">Payment</legend>
        <select name="payment_token" className={input} defaultValue="tok_visa" aria-label="Test card">
          <option value="tok_visa">Test card — approved (tok_visa)</option>
          <option value="tok_decline">Test card — declined (tok_decline)</option>
          <option value="tok_insufficient_funds">Test card — insufficient funds</option>
        </select>
        <p className="text-xs text-slate-500">Development payment gateway. No real card is charged.</p>
      </fieldset>

      {(extrasTotal > 0 || Number(discount) > 0) && (
        <p className="-mb-3 self-end text-sm text-slate-600">
          Fare {fmt(String(fare))}
          {extrasTotal > 0 && <> + seats and bags {fmt(String(extrasTotal))}</>}
          {Number(discount) > 0 && <span className="text-emerald-700"> − {promo.code ?? promo.name ?? "discount"} {fmt(discount)}</span>}
        </p>
      )}
      {state.error && <p role="alert" className="text-red-600">{state.error}</p>}
      <button disabled={pending} className="self-end rounded-lg bg-brand px-6 py-3 font-medium text-white disabled:opacity-50">
        {pending ? "Booking…" : state.newTotal ? `Accept ${fmt(expected)} and pay` : `Pay ${fmt(expected)}`}
      </button>
    </form>
  );
}
