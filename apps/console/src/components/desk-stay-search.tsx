"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { STAY_LABELS, type StayDefaults, type StayProduct } from "@/lib/stay";
import { inputClass } from "./action-form";


function plusDays(days: number): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** Hotel, car or cruise search for agency staff. Results render server-side from the query string. */
export function DeskStaySearch({ product, defaults = {}, basePath }: { product: StayProduct; defaults?: StayDefaults; basePath: string }) {
  const router = useRouter();
  const m = STAY_LABELS[product];
  const nights = product === "cruise" ? 7 : product === "car" ? 5 : 3;
  const [children, setChildren] = useState(Number(defaults.children ?? 0));
  const [oneWay, setOneWay] = useState(Boolean(defaults.end_location));
  const ages = (defaults.child_ages ?? "").split(",").filter(Boolean);

  function submit(form: FormData) {
    const params = new URLSearchParams({ product });
    for (const [k, v] of form.entries()) {
      if (typeof v === "string" && v !== "" && k !== "age" && (oneWay || k !== "end_location")) {
        params.set(k, k.endsWith("location") ? v.toUpperCase().trim() : v);
      }
    }
    const childAges = form.getAll("age").map(String);
    if (childAges.length) params.set("child_ages", childAges.join(","));
    router.push(`${basePath}?${params.toString()}`);
  }

  return (
    <form action={submit} className="flex max-w-5xl flex-wrap items-end gap-3 text-sm">
      {defaults.customer && <input type="hidden" name="customer" value={defaults.customer} />}
      <label className="flex flex-col gap-1">{m.place}
        <input name="location" required minLength={3} maxLength={3} placeholder={m.placeholder} defaultValue={defaults.location} className={`${inputClass} w-28 uppercase`} />
      </label>
      <label className="flex flex-col gap-1">{m.start}
        <input name="start_date" type="date" required min={plusDays(0)} defaultValue={defaults.start_date ?? plusDays(30)} className={inputClass} />
      </label>
      <label className="flex flex-col gap-1">{m.end}
        <input name="end_date" type="date" required min={plusDays(1)} defaultValue={defaults.end_date ?? plusDays(30 + nights)} className={inputClass} />
      </label>
      <label className="flex flex-col gap-1">Adults
        <select name="adults" defaultValue={defaults.adults ?? "2"} className={inputClass}>
          {[1, 2, 3, 4, 5, 6].map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </label>
      <label className="flex flex-col gap-1">Children
        <select name="children" value={children} onChange={(e) => setChildren(Number(e.target.value))} className={inputClass}>
          {[0, 1, 2, 3, 4].map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </label>
      {product === "hotel" && (
        <label className="flex flex-col gap-1">Rooms
          <select name="rooms" defaultValue={defaults.rooms ?? "1"} className={inputClass}>
            {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
      )}
      {product === "car" && (
        <>
          <label className="flex flex-col gap-1">Pick-up time<input name="start_time" type="time" defaultValue={defaults.start_time ?? "10:00"} className={inputClass} /></label>
          <label className="flex flex-col gap-1">Drop-off time<input name="end_time" type="time" defaultValue={defaults.end_time ?? "10:00"} className={inputClass} /></label>
          <label className="flex flex-col gap-1">Driver age<input name="driver_age" type="number" min={18} max={99} defaultValue={defaults.driver_age ?? "30"} className={`${inputClass} w-20`} /></label>
          <label className="flex items-center gap-2 pb-2"><input type="checkbox" checked={oneWay} onChange={(e) => setOneWay(e.target.checked)} /> Different drop-off</label>
          {oneWay && (
            <label className="flex flex-col gap-1">Drop-off airport
              <input name="end_location" required minLength={3} maxLength={3} placeholder="LIS" defaultValue={defaults.end_location} className={`${inputClass} w-24 uppercase`} />
            </label>
          )}
        </>
      )}
      {Array.from({ length: children }, (_, i) => (
        <label key={i} className="flex flex-col gap-1">Child {i + 1} age
          <select name="age" defaultValue={ages[i] ?? "8"} className={inputClass}>
            {Array.from({ length: 18 }, (_, a) => <option key={a} value={a}>{a}</option>)}
          </select>
        </label>
      ))}
      <button className="rounded-lg bg-slate-900 px-4 py-2 text-white">{m.search}</button>
    </form>
  );
}
