"use client";

import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { PRODUCT_META, type ProductKey } from "@/lib/products";
import { SearchForm } from "./search-form";

function plusDays(days: number): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

export interface StayDefaults {
  location?: string;
  start_date?: string;
  end_date?: string;
  adults?: string;
  children?: string;
  rooms?: string;
  child_ages?: string;
  end_location?: string;
  start_time?: string;
  end_time?: string;
  driver_age?: string;
}

type Tab = "flight" | ProductKey;

/** Search tabs for the products this storefront sells (tenant setting `products`). */
export function ProductSearch({ products }: { products: string[] }) {
  const tabs: Tab[] = [
    ...(products.includes("flights") ? (["flight"] as const) : []),
    ...(Object.values(PRODUCT_META).filter((m) => products.includes(m.setting)).map((m) => m.key)),
  ];
  const [tab, setTab] = useState<Tab>(tabs[0] ?? "flight");
  if (tabs.length === 0) return <p className="text-slate-600">Booking is not available on this site yet.</p>;
  return (
    <div className="flex flex-col gap-5">
      {tabs.length > 1 && (
        <div role="tablist" className="flex flex-wrap gap-2">
          {tabs.map((t) => (
            <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
                    className={`rounded-full px-4 py-1.5 text-sm font-semibold transition ${
                      tab === t ? "bg-brand text-white" : "bg-slate-100 text-slate-600 hover:text-slate-900"}`}>
              {t === "flight" ? "Flights" : PRODUCT_META[t].tab}
            </button>
          ))}
        </div>
      )}
      {tab === "flight" ? <SearchForm /> : <StaySearchForm key={tab} product={tab} />}
    </div>
  );
}

export function StaySearchForm({ product, defaults = {} }: { product: ProductKey; defaults?: StayDefaults }) {
  const router = useRouter();
  const m = PRODUCT_META[product];
  const nights = product === "cruise" ? 7 : product === "car" ? 5 : 3;
  const [children, setChildren] = useState(Number(defaults.children ?? 0));
  const ages = (defaults.child_ages ?? "").split(",").filter(Boolean);
  const [oneWay, setOneWay] = useState(Boolean(defaults.end_location));

  function submit(form: FormData) {
    const params = new URLSearchParams();
    for (const [k, v] of form.entries()) {
      if (typeof v === "string" && v !== "" && k !== "age" && (oneWay || k !== "end_location")) {
        params.set(k, k.endsWith("location") ? v.toUpperCase().trim() : v);
      }
    }
    const childAges = form.getAll("age").map(String);
    if (childAges.length) params.set("child_ages", childAges.join(","));
    router.push(`/search/${product}?${params.toString()}`);
  }

  const input = "w-full rounded-xl border px-3.5 py-2.5 text-[0.95rem] font-medium text-slate-900";
  return (
    <form action={submit} className="grid gap-3 md:grid-cols-12">
      <Labelled label={m.place} className="md:col-span-4">
        <input name="location" required maxLength={3} minLength={3} placeholder={m.placeholder}
               defaultValue={defaults.location} className={`${input} uppercase tracking-wider`} />
      </Labelled>
      <Labelled label={m.start} className="md:col-span-4">
        <input name="start_date" type="date" required min={plusDays(0)}
               defaultValue={defaults.start_date ?? plusDays(30)} className={input} />
      </Labelled>
      <Labelled label={m.end} className="md:col-span-4">
        <input name="end_date" type="date" required min={plusDays(1)}
               defaultValue={defaults.end_date ?? plusDays(30 + nights)} className={input} />
      </Labelled>
      <Labelled label="Adults" className="md:col-span-3">
        <select name="adults" defaultValue={defaults.adults ?? "2"} className={input} aria-label="Adults">
          {[1, 2, 3, 4, 5, 6].map((n) => <option key={n} value={n}>{n} adult{n > 1 ? "s" : ""}</option>)}
        </select>
      </Labelled>
      <Labelled label="Children" className="md:col-span-3">
        <select name="children" value={children} onChange={(e) => setChildren(Number(e.target.value))}
                className={input} aria-label="Children">
          {[0, 1, 2, 3, 4].map((n) => <option key={n} value={n}>{n} child{n === 1 ? "" : "ren"}</option>)}
        </select>
      </Labelled>
      {product === "hotel" ? (
        <Labelled label="Rooms" className="md:col-span-3">
          <select name="rooms" defaultValue={defaults.rooms ?? "1"} className={input} aria-label="Rooms">
            {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n} room{n > 1 ? "s" : ""}</option>)}
          </select>
        </Labelled>
      ) : product === "car" ? (
        <Labelled label="Driver age" className="md:col-span-3">
          <input name="driver_age" type="number" min={18} max={99} defaultValue={defaults.driver_age ?? "30"} className={input} />
        </Labelled>
      ) : <div className="hidden md:col-span-3 md:block" />}
      {product === "car" && (
        <div className="flex flex-wrap items-end gap-3 md:col-span-12">
          <Labelled label="Pick-up time">
            <input name="start_time" type="time" defaultValue={defaults.start_time ?? "10:00"} className={`${input} w-32`} />
          </Labelled>
          <Labelled label="Drop-off time">
            <input name="end_time" type="time" defaultValue={defaults.end_time ?? "10:00"} className={`${input} w-32`} />
          </Labelled>
          <label className="flex items-center gap-2 pb-3 text-sm text-slate-600">
            <input type="checkbox" checked={oneWay} onChange={(e) => setOneWay(e.target.checked)} /> Return to a different place
          </label>
          {oneWay && (
            <Labelled label="Drop-off airport">
              <input name="end_location" required maxLength={3} minLength={3} placeholder="LIS"
                     defaultValue={defaults.end_location} className={`${input} w-32 uppercase tracking-wider`} />
            </Labelled>
          )}
        </div>
      )}
      {children > 0 && (
        <div className="flex flex-wrap items-end gap-3 md:col-span-12">
          {Array.from({ length: children }, (_, i) => (
            <Labelled key={i} label={`Child ${i + 1} age`}>
              <select name="age" defaultValue={ages[i] ?? "8"} className={`${input} w-28`} aria-label={`Child ${i + 1} age`}>
                {Array.from({ length: 18 }, (_, a) => <option key={a} value={a}>{a}</option>)}
              </select>
            </Labelled>
          ))}
        </div>
      )}
      <div className="flex items-end md:col-span-3">
        <button className="flex w-full items-center justify-center gap-2 rounded-xl bg-brand-accent px-5 py-3 font-semibold text-white">
          {m.search}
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
