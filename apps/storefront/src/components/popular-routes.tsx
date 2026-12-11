"use client";

import Link from "next/link";

const ROUTES = [
  { from: "LHR", to: "JFK", city: "New York", tint: "from-sky-500 to-indigo-600" },
  { from: "LHR", to: "DXB", city: "Dubai", tint: "from-amber-500 to-rose-500" },
  { from: "LHR", to: "BCN", city: "Barcelona", tint: "from-orange-400 to-pink-500" },
  { from: "LHR", to: "SIN", city: "Singapore", tint: "from-emerald-500 to-teal-600" },
];

function inDays(days: number): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** Shortcut cards that run a one-way search a month out. */
export function PopularRoutes() {
  const date = inDays(30);
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {ROUTES.map((r) => (
        <Link key={r.to}
              href={`/flights?origin=${r.from}&destination=${r.to}&departure_date=${date}&adults=1&children=0&cabin=economy`}
              className={`group relative flex h-36 flex-col justify-end overflow-hidden rounded-2xl bg-gradient-to-br ${r.tint} p-5 text-white shadow-md transition hover:-translate-y-1 hover:shadow-xl`}>
          <svg className="absolute -right-4 -top-4 h-28 w-28 rotate-12 text-white/15 transition group-hover:translate-x-2 group-hover:-translate-y-2"
               viewBox="0 0 24 24" fill="currentColor" aria-hidden>
            <path d="M21 15.5v-2l-8-5V3.5a1.5 1.5 0 00-3 0V8.5l-8 5v2l8-2.5V18l-2 1.5V21l3.5-1 3.5 1v-1.5L13 18v-5z" />
          </svg>
          <span className="text-xs font-medium uppercase tracking-widest text-white/80">{r.from} → {r.to}</span>
          <span className="text-xl font-semibold">{r.city}</span>
          <span className="mt-1 text-xs text-white/80 opacity-0 transition group-hover:opacity-100">See fares →</span>
        </Link>
      ))}
    </div>
  );
}
