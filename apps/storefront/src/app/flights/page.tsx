import { serverApi, type Schemas } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { FareRulesDisclosure } from "@/components/fare-rules";
import { JourneyRow } from "@/components/journey";
import { SearchForm, SearchFormFallback, type SearchDefaults } from "@/components/search-form";
import { money } from "@/lib/format";

type Query = Record<string, string | string[] | undefined>;

export default function FlightsPage({ searchParams }: PageProps<"/flights">) {
  return (
    <>
      <section className="card p-6">
        <Suspense fallback={<SearchFormFallback />}>
          <Form searchParams={searchParams} />
        </Suspense>
      </section>
      <Suspense fallback={<ResultsSkeleton />}>
        <Results searchParams={searchParams} />
      </Suspense>
    </>
  );
}

function ResultsSkeleton() {
  return (
    <section className="flex flex-col gap-3" aria-label="Searching flights">
      <p className="flex items-center gap-2 text-sm text-slate-500">
        <span className="h-4 w-4 animate-spin rounded-full border-2 border-brand border-r-transparent" /> Searching flights…
      </p>
      {[0, 1, 2].map((i) => <div key={i} className="h-32 animate-pulse rounded-2xl bg-white ring-1 ring-slate-200" />)}
    </section>
  );
}

function Empty({ title, text, tone = "plain" }: { title: string; text: string; tone?: "plain" | "error" }) {
  return (
    <div role={tone === "error" ? "alert" : undefined}
         className={`rounded-2xl border border-dashed p-10 text-center ${tone === "error" ? "border-red-200 bg-red-50" : "bg-white"}`}>
      <div className={`mx-auto mb-3 grid h-12 w-12 place-items-center rounded-full ${tone === "error" ? "bg-red-100 text-red-600" : "bg-brand-soft text-brand"}`}>
        <svg viewBox="0 0 24 24" className="h-6 w-6" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" aria-hidden>
          <circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" />
        </svg>
      </div>
      <p className="font-semibold text-slate-900">{title}</p>
      <p className="mt-1 text-sm text-slate-500">{text}</p>
    </div>
  );
}

function one(q: Query, k: string): string | undefined {
  const v = q[k];
  return Array.isArray(v) ? v[0] : v;
}

async function Form({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const defaults: SearchDefaults = Object.fromEntries(
    ["origin", "destination", "departure_date", "return_date", "adults", "children", "infants", "cabin"]
      .map((k) => [k, one(q, k)]),
  );
  return <SearchForm defaults={defaults} />;
}

async function Results({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const origin = one(q, "origin");
  const destination = one(q, "destination");
  const departure = one(q, "departure_date");
  if (!origin || !destination || !departure) return <Empty title="Where are you flying?" text="Enter a route and date above to see fares." />;

  const api = await serverApi({ storefront: true });
  const { data, error } = await api.POST("/v1/flights/search", {
    body: {
      origin, destination, departure_date: departure, return_date: one(q, "return_date") ?? null,
      adults: Number(one(q, "adults") ?? 1), children: Number(one(q, "children") ?? 0),
      infants: Number(one(q, "infants") ?? 0),
      cabin: (one(q, "cabin") ?? "economy") as Schemas["FlightSearchRequest"]["cabin"],
    },
  });
  if (error || !data) {
    return <Empty tone="error" title="Search failed" text="Check the airports and dates and try again." />;
  }
  if (data.offers.length === 0) {
    return <Empty title="No flights found" text="Try a different date or nearby airport." />;
  }
  return (
    <section className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-xl font-semibold text-slate-900">
          {origin.toUpperCase()} → {destination.toUpperCase()}
        </h2>
        <p className="text-sm text-slate-500">
          <span className="font-semibold text-slate-700">{data.offers.length}</span> options · prices include taxes and fees
        </p>
      </div>
      {data.offers.map((offer) => <OfferCard key={offer.id} offer={offer} />)}
    </section>
  );
}

function OfferCard({ offer }: { offer: Schemas["OfferOut"] }) {
  return (
    <article className="group grid overflow-hidden rounded-2xl border bg-white shadow-[0_1px_2px_rgb(15_23_42/0.04)] transition hover:-translate-y-0.5 hover:border-brand/40 hover:shadow-lg md:grid-cols-[1fr_14rem]">
      <div className="flex flex-col justify-center gap-6 p-5 sm:px-7">
        {offer.journeys.map((j, i) => <JourneyRow key={i} journey={j} />)}
      </div>
      <div className="flex flex-col justify-center gap-3 border-t bg-slate-50/70 p-5 md:border-l md:border-t-0">
        <div className="flex flex-col gap-1.5 md:items-end md:text-right">
          <span className="self-start rounded-full bg-brand-soft px-2.5 py-0.5 text-xs font-semibold uppercase tracking-wide text-brand md:self-end">
            {offer.fare.brand}
          </span>
          <div className="text-3xl font-semibold tabular-nums tracking-tight text-slate-900">
            {money(offer.price.total_amount, offer.price.currency)}
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-xs md:justify-end">
            <span className="text-slate-500">incl. {money(offer.price.fees_amount, offer.price.currency)} fees</span>
            <span className={`rounded-full px-2 py-0.5 ${offer.fare.refundable ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-600"}`}>
              {offer.fare.refundable ? "Refundable" : "Non-refundable"}
            </span>
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-600">
              {offer.fare.checked_bags} bag{offer.fare.checked_bags === 1 ? "" : "s"}
            </span>
          </div>
        </div>
        <Link href={`/book/${offer.id}`}
              className="flex items-center justify-center gap-1 rounded-xl bg-brand px-4 py-2.5 text-sm font-semibold text-white">
          Select <span aria-hidden className="transition group-hover:translate-x-0.5">→</span>
        </Link>
      </div>
      <div className="md:col-span-2"><FareRulesDisclosure fare={offer.fare} currency={offer.price.currency} /></div>
    </article>
  );
}
