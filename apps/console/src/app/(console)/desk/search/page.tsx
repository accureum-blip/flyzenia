import { Suspense } from "react";
import { DeskSearchFallback, DeskSearchForm, type SearchDefaults } from "@/components/desk-search-form";
import { OfferResults } from "@/components/offer-results";
import { Loading, one, type Query } from "../ui";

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
  return <OfferResults q={await searchParams} offerPath="/desk/offer" hint="Prices shown are in your agency's currency and include fees." />;
}
