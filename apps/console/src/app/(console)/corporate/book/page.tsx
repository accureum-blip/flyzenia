import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { DeskSearchFallback, DeskSearchForm, type SearchDefaults } from "@/components/desk-search-form";
import { JourneyRow } from "@/components/journey";
import { money } from "@/lib/format";
import { DeskRefused, Loading, one, type Query } from "../../desk/ui";

export default function CorporateSearchPage({ searchParams }: PageProps<"/corporate/book">) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Book a trip</h1>
      <Suspense fallback={<DeskSearchFallback />}><Form searchParams={searchParams} /></Suspense>
      <Suspense fallback={<Loading />}><Results searchParams={searchParams} /></Suspense>
    </div>
  );
}

const KEYS = ["origin", "destination", "departure_date", "return_date", "cabin"] as const;

async function Form({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const defaults: SearchDefaults = Object.fromEntries(KEYS.map((k) => [k, one(q, k)]).filter(([, v]) => v));
  return <DeskSearchForm defaults={defaults} basePath="/corporate/book" oneTraveller />;
}

async function Results({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const origin = one(q, "origin");
  const destination = one(q, "destination");
  const departure = one(q, "departure_date");
  if (!origin || !destination || !departure) {
    return <p className="text-sm text-slate-500">Business trips are for one traveller. You&apos;ll see whether a flight is within policy before you book.</p>;
  }
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/flights/search", {
    body: {
      origin, destination, departure_date: departure, return_date: one(q, "return_date") ?? null,
      adults: 1, children: 0, infants: 0,
      cabin: (one(q, "cabin") ?? "economy") as "economy" | "premium_economy" | "business" | "first",
    },
  });
  if (!data) return <DeskRefused error={error} />;
  return (
    <section className="flex max-w-5xl flex-col gap-3">
      <p className="text-sm text-slate-500">{data.offers.length} offers</p>
      {data.offers.map((o) => (
        <div key={o.id} className="grid grid-cols-[1fr_12rem] gap-6 rounded-lg border p-4">
          <div className="flex flex-col gap-3">
            {o.journeys.map((j, i) => <JourneyRow key={i} journey={j} />)}
            <div className="text-xs text-slate-500">
              {o.fare.brand} · {o.fare.refundable ? "refundable" : "non-refundable"} · {o.fare.checked_bags} checked / {o.fare.cabin_bags} cabin bag
            </div>
          </div>
          <div className="flex flex-col items-end justify-center gap-2">
            <div className="text-xl font-semibold">{money(o.price.total_amount, o.price.currency)}</div>
            <Link href={`/corporate/book/${o.id}`} className="rounded-lg bg-slate-900 px-4 py-1.5 text-sm text-white">Select</Link>
          </div>
        </div>
      ))}
    </section>
  );
}
