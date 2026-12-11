"use client";

import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";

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

  const input = "w-full rounded-xl border px-3.5 py-2.5 text-[0.95rem] font-medium text-slate-900";
  return (
    <form action={submit} className="grid gap-3 md:grid-cols-12">
      <div className="flex items-center gap-1 self-start rounded-full bg-slate-100 p-1 text-sm md:col-span-12 md:justify-self-start">
        {([["One way", false], ["Return", true]] as const).map(([label, value]) => (
          <label key={label}
                 className={`cursor-pointer rounded-full px-4 py-1.5 font-medium transition ${
                   roundTrip === value ? "bg-white text-brand shadow-sm" : "text-slate-500 hover:text-slate-800"
                 }`}>
            <input type="radio" className="sr-only" checked={roundTrip === value} onChange={() => setRoundTrip(value)} />
            {label}
          </label>
        ))}
      </div>
      <Labelled label="From" className="md:col-span-3">
        <input name="origin" required maxLength={3} minLength={3} placeholder="LHR"
               defaultValue={defaults.origin} className={`${input} uppercase tracking-wider`} />
      </Labelled>
      <Labelled label="To" className="md:col-span-3">
        <input name="destination" required maxLength={3} minLength={3} placeholder="JFK"
               defaultValue={defaults.destination} className={`${input} uppercase tracking-wider`} />
      </Labelled>
      <Labelled label="Depart" className="md:col-span-3">
        <input name="departure_date" type="date" required min={plusDays(0)}
               defaultValue={defaults.departure_date ?? plusDays(30)} className={input} />
      </Labelled>
      <Labelled label="Return" className="md:col-span-3">
        <input name="return_date" type="date" disabled={!roundTrip} min={plusDays(0)}
               defaultValue={defaults.return_date ?? plusDays(37)} className={`${input} disabled:opacity-40`} />
      </Labelled>
      <Labelled label="Adults" className="md:col-span-3">
        <select name="adults" defaultValue={defaults.adults ?? "1"} className={input} aria-label="Adults">
          {[1, 2, 3, 4, 5, 6].map((n) => <option key={n} value={n}>{n} adult{n > 1 ? "s" : ""}</option>)}
        </select>
      </Labelled>
      <Labelled label="Children" className="md:col-span-3">
        <select name="children" defaultValue={defaults.children ?? "0"} className={input} aria-label="Children">
          {[0, 1, 2, 3, 4].map((n) => <option key={n} value={n}>{n} child{n === 1 ? "" : "ren"}</option>)}
        </select>
      </Labelled>
      <Labelled label="Cabin" className="md:col-span-3">
        <select name="cabin" defaultValue={defaults.cabin ?? "economy"} className={input} aria-label="Cabin">
          <option value="economy">Economy</option>
          <option value="premium_economy">Premium</option>
          <option value="business">Business</option>
          <option value="first">First</option>
        </select>
      </Labelled>
      <div className="flex items-end md:col-span-3">
        <button className="flex w-full items-center justify-center gap-2 rounded-xl bg-brand-accent px-5 py-3 font-semibold text-white">
          <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth={2.5} strokeLinecap="round" aria-hidden>
            <circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" />
          </svg>
          Search flights
        </button>
      </div>
    </form>
  );
}

function Labelled({ label, className, children }: { label: string; className?: string; children: ReactNode }) {
  return (
    <label className={`flex flex-col gap-1.5 ${className ?? ""}`}>
      <span className="text-[0.7rem] font-semibold uppercase tracking-wider text-slate-500">{label}</span>
      {children}
    </label>
  );
}

/** Static placeholder rendered into the prerendered shell (the form reads today's date). */
export function SearchFormFallback() {
  return <div className="h-44 animate-pulse rounded-xl bg-slate-100" aria-label="Loading search form" />;
}
