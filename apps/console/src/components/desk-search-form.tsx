"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { inputClass } from "./action-form";

function plusDays(days: number): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

export type SearchDefaults = Partial<Record<"origin" | "destination" | "departure_date" | "return_date" | "adults" | "children" | "infants" | "cabin" | "customer", string>>;

/** Flight search for agents. Results render server-side from the query string. */
export function DeskSearchForm({ defaults = {}, basePath = "/desk/search", oneTraveller = false }: {
  defaults?: SearchDefaults; basePath?: string; /** Hide passenger counts (corporate trips are for one traveller). */ oneTraveller?: boolean;
}) {
  const router = useRouter();
  const [roundTrip, setRoundTrip] = useState(Boolean(defaults.return_date));

  function submit(form: FormData) {
    const params = new URLSearchParams();
    for (const [k, v] of form.entries()) {
      if (typeof v !== "string" || v === "" || (!roundTrip && k === "return_date")) continue;
      params.set(k, ["origin", "destination"].includes(k) ? v.toUpperCase().trim() : v);
    }
    router.push(`${basePath}?${params.toString()}`);
  }

  return (
    <form action={submit} className="grid max-w-5xl grid-cols-6 items-end gap-3 text-sm">
      {defaults.customer && <input type="hidden" name="customer" value={defaults.customer} />}
      <div className="col-span-6 flex gap-4">
        <label><input type="radio" checked={!roundTrip} onChange={() => setRoundTrip(false)} /> One way</label>
        <label><input type="radio" checked={roundTrip} onChange={() => setRoundTrip(true)} /> Return</label>
      </div>
      <input name="origin" required minLength={3} maxLength={3} placeholder="From" aria-label="From" defaultValue={defaults.origin} className={`${inputClass} uppercase`} />
      <input name="destination" required minLength={3} maxLength={3} placeholder="To" aria-label="To" defaultValue={defaults.destination} className={`${inputClass} uppercase`} />
      <input name="departure_date" type="date" required min={plusDays(0)} aria-label="Depart" defaultValue={defaults.departure_date ?? plusDays(21)} className={inputClass} />
      <input name="return_date" type="date" disabled={!roundTrip} min={plusDays(0)} aria-label="Return" defaultValue={defaults.return_date ?? plusDays(28)} className={`${inputClass} disabled:opacity-40`} />
      <div className={oneTraveller ? "hidden" : "flex gap-1"}>
        <select name="adults" defaultValue={defaults.adults ?? "1"} className={inputClass} aria-label="Adults">
          {[1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => <option key={n} value={n}>{n} ad</option>)}
        </select>
        <select name="children" defaultValue={defaults.children ?? "0"} className={inputClass} aria-label="Children">
          {[0, 1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n} ch</option>)}
        </select>
        <select name="infants" defaultValue={defaults.infants ?? "0"} className={inputClass} aria-label="Infants">
          {[0, 1, 2, 3].map((n) => <option key={n} value={n}>{n} inf</option>)}
        </select>
      </div>
      <div className="flex gap-2">
        <select name="cabin" defaultValue={defaults.cabin ?? "economy"} className={inputClass} aria-label="Cabin">
          <option value="economy">Economy</option><option value="premium_economy">Premium</option>
          <option value="business">Business</option><option value="first">First</option>
        </select>
        <button className="rounded-lg bg-slate-900 px-4 py-1.5 text-white">Search</button>
      </div>
    </form>
  );
}

export function DeskSearchFallback() {
  return <div className="h-16 max-w-5xl animate-pulse rounded-lg bg-slate-100" aria-label="Loading search form" />;
}
