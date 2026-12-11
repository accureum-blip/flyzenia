import { Suspense, type ReactNode } from "react";
import { PopularRoutes } from "@/components/popular-routes";
import { SearchForm, SearchFormFallback } from "@/components/search-form";
import { currentTenant } from "@/lib/tenant";

export default function Home() {
  return (
    <Suspense fallback={<Hero><SearchFormFallback /></Hero>}>
      <Storefront />
    </Suspense>
  );
}

/** Full-width brand-coloured band; the search card overlaps its lower edge. */
function Hero({ heading, text, children }: { heading?: string; text?: string | null; children: ReactNode }) {
  return (
    <section className="relative left-1/2 -mt-8 w-screen -translate-x-1/2">
      <div className="relative overflow-hidden bg-[radial-gradient(120%_90%_at_10%_0%,var(--brand)_0%,var(--brand-deep)_70%)] pb-36 pt-16 text-white">
        <div className="pointer-events-none absolute -right-24 -top-24 h-96 w-96 rounded-full bg-white/10 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-32 left-10 h-80 w-80 rounded-full bg-brand-accent/25 blur-3xl" />
        <svg className="pointer-events-none absolute inset-x-0 top-10 h-48 w-full text-white/20" viewBox="0 0 1200 200" preserveAspectRatio="none" fill="none" aria-hidden>
          <path d="M-20 170C250 40 600 0 1220 90" stroke="currentColor" strokeWidth="1.5" strokeDasharray="6 9" />
        </svg>
        <svg className="animate-drift pointer-events-none absolute top-14 h-7 w-7 rotate-[70deg] text-white/60" viewBox="0 0 24 24" fill="currentColor" aria-hidden>
          <path d="M21 15.5v-2l-8-5V3.5a1.5 1.5 0 00-3 0V8.5l-8 5v2l8-2.5V18l-2 1.5V21l3.5-1 3.5 1v-1.5L13 18v-5z" />
        </svg>
        <div className="relative mx-auto max-w-6xl px-6">
          <h1 className="max-w-2xl text-4xl font-semibold leading-tight sm:text-5xl">{heading ?? "Where to next?"}</h1>
          {text && <p className="mt-4 max-w-xl text-lg text-white/80">{text}</p>}
        </div>
      </div>
      <div className="relative mx-auto -mt-28 max-w-6xl px-6">
        <div className="card animate-fade-up p-6 sm:p-8">{children}</div>
      </div>
    </section>
  );
}

const PERKS = [
  { title: "Fair, final prices", text: "Taxes and fees are included in every price you see.", icon: "M12 2v20m5-16H9.5a3.5 3.5 0 000 7h5a3.5 3.5 0 010 7H6" },
  { title: "Secure checkout", text: "Card payments are protected and never stored on our servers.", icon: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3zM9 12l2 2 4-4" },
  { title: "Help when you need it", text: "Manage trips online or talk to our support team.", icon: "M4 12a8 8 0 0116 0v5a2 2 0 01-2 2h-2v-6h4M4 13h4v6H6a2 2 0 01-2-2v-4" },
];

async function Storefront() {
  const tenant = await currentTenant();
  if (!tenant) {
    return (
      <section className="card mx-auto mt-10 max-w-lg p-10 text-center">
        <div className="mx-auto mb-4 grid h-12 w-12 place-items-center rounded-full bg-slate-100 text-xl">✈︎</div>
        <h1 className="mb-2 text-2xl font-semibold">This storefront is not available</h1>
        <p className="text-slate-600">The address is not set up, or the site is temporarily offline.</p>
      </section>
    );
  }
  const b = tenant.branding;
  const flights = tenant.products.includes("flights");
  return (
    <>
      <Hero heading={b.hero_heading ?? undefined} text={b.hero_text ?? b.tagline}>
        {flights ? (
          <Suspense fallback={<SearchFormFallback />}>
            <SearchForm />
          </Suspense>
        ) : (
          <p className="text-slate-600">Flight booking is not available on this site yet.</p>
        )}
        <p className="mt-5 border-t pt-4 text-xs text-slate-500">
          Development data: any 3-letter airport codes work. Test cards: <code>tok_visa</code> (approved),{" "}
          <code>tok_decline</code> (declined).
        </p>
      </Hero>

      <section className="grid gap-4 md:grid-cols-3">
        {PERKS.map((p) => (
          <div key={p.title} className="flex gap-4 rounded-2xl border bg-white p-5">
            <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-brand-soft text-brand">
              <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                <path d={p.icon} />
              </svg>
            </span>
            <span>
              <span className="block font-semibold text-slate-900">{p.title}</span>
              <span className="text-sm text-slate-500">{p.text}</span>
            </span>
          </div>
        ))}
      </section>

      {flights && (
        <section className="flex flex-col gap-4">
          <div>
            <h2 className="text-2xl font-semibold text-slate-900">Popular right now</h2>
            <p className="text-sm text-slate-500">One-way fares a month from today.</p>
          </div>
          <Suspense><PopularRoutes /></Suspense>
        </section>
      )}
    </>
  );
}
