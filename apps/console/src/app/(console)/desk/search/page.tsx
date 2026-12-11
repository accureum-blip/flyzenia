import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { DeskSearchFallback, DeskSearchForm, type SearchDefaults } from "@/components/desk-search-form";
import { JourneyRow } from "@/components/journey";
import { money } from "@/lib/format";
import { DeskRefused, Loading, one, type Query } from "../ui";

export default function DeskSearchPage({ searchParams }: PageProps<"/desk/search">) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Search &amp; book</h1>
      <Suspense fallback={<DeskSearchFallback />}><Form searchParams={searchParams} /></Suspense>
      <Suspense fallback={<Loading />}><Results searchParams={searchParams} /></Suspense>
    </div>
  );
}

const KEYS = ["origin", "destination", "departure_date", "return_date", "adults", "children", "infants", "cabin", "customer"] as const;

async function Form({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const defaults: SearchDefaults = Object.fromEntries(KEYS.map((k) => [k, one(q, k)]).filter(([, v]) => v));
  return <DeskSearchForm defaults={defaults} />;
}

async function Results({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const origin = one(q, "origin");
  const destination = one(q, "destination");
  const departure = one(q, "departure_date");
  if (!origin || !destination || !departure) {
    return <p className="text-sm text-slate-500">Prices shown are in your agency&apos;s currency and include fees.</p>;
  }
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/flights/search", {
    body: {
      origin, destination, departure_date: departure, return_date: one(q, "return_date") ?? null,
      adults: Number(one(q, "adults") ?? 1), children: Number(one(q, "children") ?? 0),
      infants: Number(one(q, "infants") ?? 0),
      cabin: (one(q, "cabin") ?? "economy") as "economy" | "premium_economy" | "business" | "first",
    },
  });
  if (!data) return <DeskRefused error={error} />;
  const customer = one(q, "customer");
  return (
    <section className="flex max-w-5xl flex-col gap-3">
      <p className="text-sm text-slate-500">
        {data.offers.length} offers · {data.providers_queried} providers{data.providers_failed ? ` (${data.providers_failed} unavailable)` : ""}
      </p>
      {data.providers && data.providers.length > 0 && (
        <div className="flex flex-wrap gap-2 text-xs">
          {data.providers.map((p) => (
            <span key={p.code} title={p.error ?? undefined}
                  className={`rounded-full px-2.5 py-1 ring-1 ${p.error ? "bg-red-50 text-red-700 ring-red-200" : "bg-indigo-50 text-indigo-700 ring-indigo-200"}`}>
              <strong className="font-semibold">{p.name}</strong>{" "}
              {p.error ? "unavailable" : `${p.shown} shown${p.offers !== p.shown ? ` of ${p.offers}` : ""}`}
            </span>
          ))}
        </div>
      )}
      {data.offers.map((o) => (
        <div key={o.id} className="grid grid-cols-[1fr_12rem] gap-6 rounded-lg border p-4">
          <div className="flex flex-col gap-3">
            {o.journeys.map((j, i) => <JourneyRow key={i} journey={j} />)}
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
              {o.source && (
                <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700 ring-1 ring-indigo-200" title={`Connection: ${o.source.code}`}>
                  via {o.source.name}
                </span>
              )}
              <span>{o.fare.brand} · {o.fare.refundable ? "refundable" : "non-refundable"} · {o.fare.checked_bags} checked / {o.fare.cabin_bags} cabin bag</span>
            </div>
          </div>
          <div className="flex flex-col items-end justify-center gap-2">
            <div className="text-xl font-semibold">{money(o.price.total_amount, o.price.currency)}</div>
            <div className="text-xs text-slate-500">fare {money(o.price.fare_amount, o.price.currency)} + fees {money(o.price.fees_amount, o.price.currency)}</div>
            {o.price.partner && (
              <div className="text-xs text-slate-500">
                net {money(o.price.partner.net_amount, o.price.currency)} · commission {money(o.price.partner.commission_amount, o.price.currency)}
              </div>
            )}
            <Link href={`/desk/offer/${o.id}${customer ? `?customer=${customer}` : ""}`}
                  className="rounded-lg bg-slate-900 px-4 py-1.5 text-sm text-white">Select</Link>
          </div>
        </div>
      ))}
    </section>
  );
}
