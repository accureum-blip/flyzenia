import { serverApi, type Schemas } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { JourneyRow } from "@/components/journey";
import { SearchForm, SearchFormFallback, type SearchDefaults } from "@/components/search-form";
import { money } from "@/lib/format";

type Query = Record<string, string | string[] | undefined>;

export default function FlightsPage({ searchParams }: PageProps<"/flights">) {
  return (
    <>
      <section className="rounded-xl border bg-white p-6 shadow-sm">
        <Suspense fallback={<SearchFormFallback />}>
          <Form searchParams={searchParams} />
        </Suspense>
      </section>
      <Suspense fallback={<p className="text-gray-500">Searching flights…</p>}>
        <Results searchParams={searchParams} />
      </Suspense>
    </>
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
  if (!origin || !destination || !departure) return <p className="text-gray-500">Enter a route to search.</p>;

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
    return <p role="alert" className="text-red-600">Search failed. Check the airports and dates and try again.</p>;
  }
  if (data.offers.length === 0) {
    return <p className="text-gray-600">No flights found for this route and date.</p>;
  }
  return (
    <section className="flex flex-col gap-3">
      <p className="text-sm text-gray-500">{data.offers.length} options · prices include taxes and fees</p>
      {data.offers.map((offer) => <OfferCard key={offer.id} offer={offer} />)}
    </section>
  );
}

function OfferCard({ offer }: { offer: Schemas["OfferOut"] }) {
  return (
    <article className="grid gap-4 rounded-xl border bg-white p-5 shadow-sm md:grid-cols-[1fr_12rem]">
      <div className="flex flex-col gap-4">
        {offer.journeys.map((j, i) => <JourneyRow key={i} journey={j} />)}
      </div>
      <div className="flex flex-col items-end justify-between gap-2 border-l pl-4">
        <div className="text-right">
          <div className="text-xs uppercase tracking-wide text-gray-500">{offer.fare.brand}</div>
          <div className="text-2xl font-semibold">{money(offer.price.total_amount, offer.price.currency)}</div>
          <div className="text-xs text-gray-500">
            incl. {money(offer.price.fees_amount, offer.price.currency)} fees ·{" "}
            {offer.fare.refundable ? "refundable" : "non-refundable"} · {offer.fare.checked_bags} bag
          </div>
        </div>
        <Link href={`/book/${offer.id}`} className="rounded bg-sky-700 px-4 py-2 text-sm font-medium text-white">
          Select
        </Link>
      </div>
    </article>
  );
}
