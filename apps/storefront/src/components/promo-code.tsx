"use client";

import { useState, useTransition } from "react";
import { NO_PROMO, type Promo, type PromoProduct } from "@/lib/promo";
import { quotePromo } from "@/lib/promo-actions";

interface Props {
  offerId: string;
  product: PromoProduct;
  currency: string;
  promo: Promo;
  onChange: (promo: Promo) => void;
}

/** Promo code entry at checkout. Shows the automatic offer the trip already gets, if any. */
export function PromoCode({ offerId, product, currency, promo, onChange }: Props) {
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, start] = useTransition();
  const fmt = (v: string) => new Intl.NumberFormat("en", { style: "currency", currency }).format(Number(v));
  const has = Number(promo.discount) > 0;

  const apply = (value: string | null) => start(async () => {
    const next = await quotePromo(offerId, product, value);
    if (next.error) {
      setError(next.error);
      return;
    }
    setError(null);
    onChange(next);
    if (value) setCode("");
  });

  return (
    <fieldset className="grid gap-3 card p-5">
      <legend className="px-1 text-sm font-semibold">Promo code</legend>
      {has && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
          <span>
            {promo.code ? <span className="mr-2 rounded bg-emerald-700 px-1.5 py-0.5 font-mono text-xs text-white">{promo.code}</span> : "Offer: "}
            <strong>{promo.name}</strong> · you save {fmt(promo.discount)}
            {promo.description && <span className="block text-xs text-emerald-700">{promo.description}</span>}
          </span>
          {promo.code && (
            <button type="button" disabled={pending} onClick={() => { onChange(NO_PROMO); apply(null); }}
                    className="text-xs font-medium underline">Remove</button>
          )}
        </div>
      )}
      <div className="flex gap-2">
        <input value={code} onChange={(e) => setCode(e.target.value)} placeholder={has && !promo.code ? "Have a code? It replaces the offer" : "Enter a code"}
               aria-label="Promo code" maxLength={30}
               onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (code.trim()) apply(code); } }}
               className="w-full rounded-lg border px-3 py-2 font-mono uppercase" />
        <button type="button" disabled={pending || !code.trim()} onClick={() => apply(code)}
                className="rounded-lg border border-brand px-4 py-2 font-medium text-brand hover:bg-brand-soft disabled:opacity-50">
          {pending ? "Checking…" : "Apply"}
        </button>
      </div>
      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
    </fieldset>
  );
}
