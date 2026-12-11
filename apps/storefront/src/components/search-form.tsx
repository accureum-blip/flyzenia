"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

function plusDays(days: number): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

export interface SearchDefaults {
  origin?: string;
  destination?: string;
  departure_date?: string;
  return_date?: string;
  adults?: string;
  children?: string;
  infants?: string;
  cabin?: string;
}

export function SearchForm({ defaults = {} }: { defaults?: SearchDefaults }) {
  const router = useRouter();
  const [roundTrip, setRoundTrip] = useState(Boolean(defaults.return_date));

  function submit(form: FormData) {
    const params = new URLSearchParams();
    for (const [k, v] of form.entries()) {
      if (typeof v === "string" && v !== "" && (roundTrip || k !== "return_date")) params.set(k, v.toUpperCase().trim());
    }
    params.set("cabin", String(form.get("cabin") ?? "economy"));
    router.push(`/flights?${params.toString()}`);
  }

  const input = "rounded border px-3 py-2 w-full";
  return (
    <form action={submit} className="grid gap-3 md:grid-cols-6">
      <div className="md:col-span-6 flex gap-4 text-sm">
        <label><input type="radio" checked={!roundTrip} onChange={() => setRoundTrip(false)} /> One way</label>
        <label><input type="radio" checked={roundTrip} onChange={() => setRoundTrip(true)} /> Return</label>
      </div>
      <input name="origin" required maxLength={3} minLength={3} placeholder="From (e.g. LHR)"
             defaultValue={defaults.origin} className={`${input} uppercase`} />
      <input name="destination" required maxLength={3} minLength={3} placeholder="To (e.g. JFK)"
             defaultValue={defaults.destination} className={`${input} uppercase`} />
      <input name="departure_date" type="date" required min={plusDays(0)}
             defaultValue={defaults.departure_date ?? plusDays(30)} className={input} />
      <input name="return_date" type="date" disabled={!roundTrip} min={plusDays(0)}
             defaultValue={defaults.return_date ?? plusDays(37)} className={`${input} disabled:opacity-40`} />
      <div className="flex gap-2">
        <select name="adults" defaultValue={defaults.adults ?? "1"} className={input} aria-label="Adults">
          {[1, 2, 3, 4, 5, 6].map((n) => <option key={n} value={n}>{n} adult{n > 1 ? "s" : ""}</option>)}
        </select>
        <select name="children" defaultValue={defaults.children ?? "0"} className={input} aria-label="Children">
          {[0, 1, 2, 3, 4].map((n) => <option key={n} value={n}>{n} child</option>)}
        </select>
      </div>
      <div className="flex gap-2">
        <select name="cabin" defaultValue={defaults.cabin ?? "economy"} className={input} aria-label="Cabin">
          <option value="economy">Economy</option>
          <option value="premium_economy">Premium</option>
          <option value="business">Business</option>
          <option value="first">First</option>
        </select>
        <button className="rounded bg-brand-accent px-4 py-2 font-medium text-white">Search</button>
      </div>
    </form>
  );
}

/** Static placeholder rendered into the prerendered shell (the form reads today's date). */
export function SearchFormFallback() {
  return <div className="h-24 animate-pulse rounded bg-slate-100" aria-label="Loading search form" />;
}
