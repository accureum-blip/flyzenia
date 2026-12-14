"use client";

import { useActionState, useState } from "react";
import { PromoCode } from "@/components/promo-code";
import { cents, type Promo, type PromoProduct } from "@/lib/promo";
import { reserveAndPay, type ReserveState } from "./actions";

interface Props {
  product: string;
  offerId: string;
  total: string;
  currency: string;
  guests: Record<string, number>;
  email: string;
  actionKey: string;
  /** Cruises paid in two parts: what the card pays now. */
  deposit?: string | null;
  /** The automatic offer the trip gets, if any. */
  promo: Promo;
}

const input = "rounded-lg border px-3 py-2 w-full";

export function ReserveForm({ product, offerId, total, currency, guests, email, actionKey, deposit, promo: initialPromo }: Props) {
  const [state, action, pending] = useActionState<ReserveState, FormData>(reserveAndPay, {});
  const [promo, setPromo] = useState<Promo>(initialPromo);
  const list = (["adult", "child"] as const).flatMap((t) => Array(guests[t] ?? 0).fill(t) as string[]);
  const price = state.newTotal ?? total;
  const discount = state.newTotal && state.promoFor === (promo.code ?? "") ? (state.discount ?? "0") : promo.discount;
  // On a deposit the discount comes off the balance; the deposit stays the same.
  const expected = ((cents(price) - cents(discount)) / 100).toFixed(2);
  const fmt = (v: string) => new Intl.NumberFormat("en", { style: "currency", currency }).format(Number(v));
  return (
    <form action={action} className="flex flex-col gap-6">
      <input type="hidden" name="product" value={product} />
      <input type="hidden" name="offer_id" value={offerId} />
      <input type="hidden" name="action_key" value={actionKey} />
      <input type="hidden" name="expected_total" value={expected} />
      <input type="hidden" name="guest_count" value={list.length} />
      <input type="hidden" name="promo_code" value={promo.code ?? ""} />
      {list.map((type, i) => (
        <fieldset key={i} className="grid gap-3 card p-5 md:grid-cols-3">
          <legend className="px-1 text-sm font-semibold capitalize">
            Guest {i + 1} · {type}{i === 0 ? " (lead guest)" : ""}
          </legend>
          <input type="hidden" name={`g${i}_type`} value={type} />
          <input name={`g${i}_given_name`} required placeholder="Given names" className={input} />
          <input name={`g${i}_family_name`} required placeholder="Family name" className={input} />
          {type === "child"
            ? <label className="text-xs text-slate-500">Date of birth
                <input name={`g${i}_date_of_birth`} type="date" required className={input} /></label>
            : <span />}
        </fieldset>
      ))}
      <fieldset className="grid gap-3 card p-5 md:grid-cols-2">
        <legend className="px-1 text-sm font-semibold">Contact</legend>
        <input name="email" type="email" required defaultValue={email} placeholder="Email for your voucher" className={input} />
        <input name="phone" type="tel" placeholder="Phone (optional)" className={input} />
      </fieldset>
      <PromoCode offerId={offerId} product={product as PromoProduct} currency={currency} promo={promo} onChange={setPromo} />
      <fieldset className="grid gap-3 card p-5">
        <legend className="px-1 text-sm font-semibold">Payment</legend>
        <select name="payment_token" className={input} defaultValue="tok_visa" aria-label="Test card">
          <option value="tok_visa">Test card — approved (tok_visa)</option>
          <option value="tok_decline">Test card — declined (tok_decline)</option>
        </select>
        <p className="text-xs text-slate-500">Development payment gateway. No real card is charged.</p>
      </fieldset>
      {Number(discount) > 0 && (
        <p className="-mb-3 self-end text-sm text-slate-600">
          Price {fmt(price)} <span className="text-emerald-700">− {promo.code ?? promo.name ?? "discount"} {fmt(discount)}</span> = {fmt(expected)}
          {deposit && <span className="block text-right text-xs">The discount comes off the balance.</span>}
        </p>
      )}
      {state.error && <p role="alert" className="text-red-600">{state.error}</p>}
      <button disabled={pending} className="self-end rounded-lg bg-brand px-6 py-3 font-medium text-white disabled:opacity-50">
        {pending ? "Booking…"
          : deposit ? (state.newTotal ? `Accept ${fmt(expected)} and pay the deposit` : `Pay deposit ${fmt(deposit)}`)
          : state.newTotal ? `Accept ${fmt(expected)} and pay` : `Pay ${fmt(expected)}`}
      </button>
    </form>
  );
}
