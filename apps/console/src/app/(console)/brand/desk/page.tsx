import { Suspense } from "react";
import { DeskSearchFallback, DeskSearchForm, type SearchDefaults } from "@/components/desk-search-form";
import { OfferResults } from "@/components/offer-results";
import { Loading, one, type Query } from "../../desk/ui";

/** The agency's own staff search with their storefront's prices and book for a customer. */
export default function AgencyDeskPage({ searchParams }: PageProps<"/brand/desk">) {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Agent desk</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Book for a customer by phone or in person. Prices are the ones on your website. After booking, send the customer a
          link to pay by card on your site; tickets are issued once they pay.
        </p>
      </div>
      <Suspense fallback={<DeskSearchFallback />}><Form searchParams={searchParams} /></Suspense>
      <Suspense fallback={<Loading />}>
        <Results searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

const KEYS = ["origin", "destination", "departure_date", "return_date", "adults", "children", "infants", "cabin", "customer"] as const;

async function Form({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const defaults: SearchDefaults = Object.fromEntries(KEYS.map((k) => [k, one(q, k)]).filter(([, v]) => v));
  return <DeskSearchForm defaults={defaults} basePath="/brand/desk" />;
}

async function Results({ searchParams }: { searchParams: Promise<Query> }) {
  return <OfferResults q={await searchParams} offerPath="/brand/desk/offer" hint="Prices are your website's, in your default currency, with your markup and fees." />;
}
