"use client";

import { useMemo, useState } from "react";

export interface ExtraService {
  id: string;
  kind: "bag" | "seat";
  passenger_type: "adult" | "child" | "infant";
  passenger_number: number;
  journey_index: number | null;
  segment_index: number | null;
  seat: string | null;
  description: string;
  max_quantity: number;
  amount: string;
}

export interface SeatMap {
  journey_index: number;
  segment_index: number;
  flight: string;
  rows: (string | null)[][];
}

export interface Extras {
  available: boolean;
  message?: string | null;
  currency: string;
  services: ExtraService[];
  seat_maps: SeatMap[];
}

/** A passenger slot on the form: type plus position within that type ("adult 2"), as the API numbers them. */
export interface Slot {
  index: number;
  type: string;
  number: number;
  label: string;
}

/** service id -> quantity */
export type Selection = Record<string, number>;

const JOURNEY = ["Outbound", "Return"];

export function selectionTotal(extras: Extras, selection: Selection): number {
  const byId = new Map(extras.services.map((s) => [s.id, s]));
  // Whole minor units, so the total matches the server's decimal arithmetic.
  const cents = Object.entries(selection).reduce(
    (sum, [id, qty]) => sum + Math.round(Number(byId.get(id)?.amount ?? 0) * 100) * qty, 0);
  return cents / 100;
}

export function ExtrasPicker({ extras, slots, journeys, selection, onChange }: {
  extras: Extras;
  slots: Slot[];
  journeys: number;
  selection: Selection;
  onChange: (next: Selection) => void;
}) {
  const fmt = (v: number | string) =>
    new Intl.NumberFormat("en", { style: "currency", currency: extras.currency }).format(Number(v));
  const seated = slots.filter((s) => s.type !== "infant");

  if (!extras.available) {
    return (
      <fieldset className="card p-5">
        <legend className="px-1 text-sm font-semibold">Seats and bags</legend>
        <p className="text-sm text-slate-500">{extras.message ?? "Seats and bags can't be added to this fare online."}</p>
      </fieldset>
    );
  }

  const bagFor = (slot: Slot, journey: number) =>
    extras.services.find((s) => s.kind === "bag" && s.passenger_type === slot.type && s.passenger_number === slot.number
      && (s.journey_index === journey || s.journey_index === null));
  const setQty = (id: string, qty: number) => {
    const next = { ...selection };
    if (qty > 0) next[id] = qty; else delete next[id];
    onChange(next);
  };
  const hasBags = extras.services.some((s) => s.kind === "bag");

  return (
    <fieldset className="flex flex-col gap-4 card p-5">
      <legend className="px-1 text-sm font-semibold">Seats and bags</legend>
      {hasBags && (
        <div className="flex flex-col gap-2">
          <h3 className="text-sm font-medium">Extra checked bags</h3>
          <table className="text-sm">
            <thead>
              <tr className="text-left text-xs text-slate-500">
                <th className="py-1 font-normal">Passenger</th>
                {Array.from({ length: journeys }, (_, j) => <th key={j} className="py-1 font-normal">{JOURNEY[j] ?? `Flight ${j + 1}`}</th>)}
              </tr>
            </thead>
            <tbody>
              {seated.map((slot) => (
                <tr key={slot.index} className="border-t">
                  <td className="py-2 pr-3">{slot.label}</td>
                  {Array.from({ length: journeys }, (_, j) => {
                    const bag = bagFor(slot, j);
                    // A bag covering every journey is shown once, under the first.
                    if (!bag || (bag.journey_index === null && j > 0)) return <td key={j} className="py-2 text-slate-400">—</td>;
                    return (
                      <td key={j} className="py-2 pr-3">
                        <select aria-label={`${bag.description}, ${slot.label}, ${JOURNEY[j] ?? ""}`}
                                value={selection[bag.id] ?? 0} onChange={(e) => setQty(bag.id, Number(e.target.value))}
                                className="rounded-lg border px-2 py-1">
                          {Array.from({ length: bag.max_quantity + 1 }, (_, q) => (
                            <option key={q} value={q}>{q === 0 ? "No extra bag" : `${q} × ${fmt(bag.amount)}`}</option>
                          ))}
                        </select>
                        <span className="ml-2 text-xs text-slate-500">{bag.description}</span>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {extras.seat_maps.map((map) => (
        <SeatPicker key={`${map.journey_index}-${map.segment_index}`} map={map} extras={extras} slots={seated}
                    selection={selection} onChange={onChange} fmt={fmt} />
      ))}
      <p className="text-xs text-slate-500">Optional. Seats and bags are charged with your fare and follow the airline&apos;s rules if you cancel.</p>
    </fieldset>
  );
}

function SeatPicker({ map, extras, slots, selection, onChange, fmt }: {
  map: SeatMap;
  extras: Extras;
  slots: Slot[];
  selection: Selection;
  onChange: (next: Selection) => void;
  fmt: (v: number | string) => string;
}) {
  const [active, setActive] = useState(0);
  const here = useMemo(() => extras.services.filter((s) => s.kind === "seat" && s.journey_index === map.journey_index
    && s.segment_index === map.segment_index), [extras, map]);
  const slot = slots[active];
  // Seat chosen by each passenger on this flight.
  const chosen = new Map<number, ExtraService>();
  for (const s of here) {
    if (!selection[s.id]) continue;
    const owner = slots.find((p) => p.type === s.passenger_type && p.number === s.passenger_number);
    if (owner) chosen.set(owner.index, s);
  }
  const takenBy = new Map([...chosen].map(([idx, s]) => [s.seat, idx]));
  const serviceFor = (seat: string, p: Slot) =>
    here.find((s) => s.seat === seat && s.passenger_type === p.type && s.passenger_number === p.number);

  const pick = (seat: string) => {
    if (!slot) return;
    const service = serviceFor(seat, slot);
    if (!service) return;
    const next = { ...selection };
    const previous = chosen.get(slot.index);
    if (previous) delete next[previous.id];
    if (previous?.seat !== seat) next[service.id] = 1;     // clicking your own seat again clears it
    onChange(next);
    const following = slots.findIndex((p, i) => i > active && !chosen.has(p.index));
    if (previous?.seat !== seat && following >= 0) setActive(following);
  };

  const prices = here.map((s) => Number(s.amount));
  const summary = [...chosen.values()].map((s) => s.seat).join(", ");

  return (
    <details className="rounded-lg border">
      <summary className="cursor-pointer px-4 py-3 text-sm">
        <span className="font-medium">Choose seats · {JOURNEY[map.journey_index] ?? `Flight ${map.journey_index + 1}`} · {map.flight}</span>
        <span className="ml-2 text-slate-500">
          {summary ? `Selected ${summary}` : prices.length ? `from ${fmt(Math.min(...prices))}` : "no seats available"}
        </span>
      </summary>
      <div className="flex flex-col gap-3 border-t px-4 py-3">
        <div className="flex flex-wrap gap-2" role="group" aria-label="Whose seat">
          {slots.map((p, i) => (
            <button type="button" key={p.index} onClick={() => setActive(i)} aria-pressed={i === active}
                    className={`rounded-full border px-3 py-1 text-xs ${i === active ? "border-brand bg-brand-soft text-brand" : ""}`}>
              {p.label}{chosen.get(p.index) ? ` · ${chosen.get(p.index)?.seat} (${fmt(chosen.get(p.index)?.amount ?? 0)})` : ""}
            </button>
          ))}
        </div>
        <div className="flex gap-4 text-xs text-slate-500">
          <Key className="border-emerald-500 bg-emerald-50">Free</Key>
          <Key className="border-sky-500 bg-sky-50">Paid</Key>
          <Key className="border-brand bg-brand text-white">Chosen</Key>
          <Key className="border-slate-200 bg-slate-200">Unavailable</Key>
        </div>
        <div className="max-h-96 overflow-auto">
          <table className="mx-auto border-separate border-spacing-1 text-xs">
            <tbody>
              {map.rows.map((row, r) => {
                const label = row.find((c) => c)?.replace(/[A-Z]+$/, "") ?? "";
                return (
                  <tr key={r}>
                    <th scope="row" className="w-6 py-0! pr-1 text-right font-normal text-slate-400">{label}</th>
                    {row.map((seat, c) => {
                      if (!seat) return <td key={c} className="w-4 py-0!" />;
                      const service = slot ? serviceFor(seat, slot) : undefined;
                      const owner = takenBy.get(seat);
                      const mine = owner !== undefined && owner === slot?.index;
                      const other = owner !== undefined && !mine;
                      const disabled = !service || other;
                      const price = service ? Number(service.amount) : 0;
                      const tone = mine ? "border-brand bg-brand text-white"
                        : other ? "border-brand bg-brand-soft text-brand"
                        : disabled ? "border-slate-200 bg-slate-200 text-slate-400"
                        : price > 0 ? "border-sky-500 bg-sky-50 hover:bg-sky-100" : "border-emerald-500 bg-emerald-50 hover:bg-emerald-100";
                      const who = owner !== undefined ? slots.find((p) => p.index === owner)?.label : undefined;
                      return (
                        <td key={c} className="py-0!">
                          <button type="button" disabled={disabled} onClick={() => pick(seat)}
                                  title={who ? `${seat}: ${who}` : service ? `${seat}: ${price > 0 ? fmt(price) : "free"}` : `${seat}: unavailable`}
                                  aria-label={who ? `Seat ${seat}, chosen for ${who}` : service ? `Seat ${seat}, ${price > 0 ? fmt(price) : "free"}` : `Seat ${seat}, unavailable`}
                                  className={`h-7 w-7 rounded-md border text-[10px] ${tone} disabled:cursor-not-allowed`}>
                            {other ? (who?.match(/\d+$/)?.[0] ?? "•") : seat.replace(/^\d+/, "")}
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </details>
  );
}

function Key({ className, children }: { className: string; children: string }) {
  return <span className="flex items-center gap-1"><span className={`inline-block h-3 w-3 rounded-sm border ${className}`} />{children}</span>;
}
