import { Suspense } from "react";
import { SearchForm, SearchFormFallback } from "@/components/search-form";

export default function Home() {
  return (
    <section className="rounded-xl border bg-white p-8 shadow-sm">
      <h1 className="mb-6 text-3xl font-semibold">Where to next?</h1>
      <Suspense fallback={<SearchFormFallback />}>
        <SearchForm />
      </Suspense>
      <p className="mt-4 text-xs text-gray-500">
        Development data: any 3-letter airport codes work. Test cards: <code>tok_visa</code> (approved),{" "}
        <code>tok_decline</code> (declined).
      </p>
    </section>
  );
}
