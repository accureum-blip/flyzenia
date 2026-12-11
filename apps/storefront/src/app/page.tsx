import { Suspense } from "react";
import { SearchForm, SearchFormFallback } from "@/components/search-form";
import { currentTenant } from "@/lib/tenant";

export default function Home() {
  return (
    <Suspense fallback={<section className="rounded-xl border bg-white p-8 shadow-sm"><SearchFormFallback /></section>}>
      <Storefront />
    </Suspense>
  );
}

async function Storefront() {
  const tenant = await currentTenant();
  if (!tenant) {
    return (
      <section className="rounded-xl border bg-white p-8">
        <h1 className="mb-2 text-2xl font-semibold">This storefront is not available</h1>
        <p className="text-gray-600">The address is not set up, or the site is temporarily offline.</p>
      </section>
    );
  }
  const b = tenant.branding;
  return (
    <section className="rounded-xl border bg-white p-8 shadow-sm">
      <h1 className="mb-2 text-3xl font-semibold">{b.hero_heading ?? "Where to next?"}</h1>
      {(b.hero_text ?? b.tagline) && <p className="mb-6 text-gray-600">{b.hero_text ?? b.tagline}</p>}
      {tenant.products.includes("flights") ? (
        <Suspense fallback={<SearchFormFallback />}>
          <SearchForm />
        </Suspense>
      ) : (
        <p className="text-gray-600">Flight booking is not available on this site yet.</p>
      )}
      <p className="mt-4 text-xs text-gray-500">
        Development data: any 3-letter airport codes work. Test cards: <code>tok_visa</code> (approved),{" "}
        <code>tok_decline</code> (declined).
      </p>
    </section>
  );
}
