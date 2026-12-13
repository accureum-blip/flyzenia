import { serverApi, type Schemas } from "@flyzenia/web-core/server";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { StaySearchForm, type StayDefaults } from "@/components/product-search";
import { SearchFormFallback } from "@/components/search-form";
import { StaySummary } from "@/components/stay-summary";
import { money } from "@/lib/format";
import { productMeta, type ProductMeta } from "@/lib/products";

type Query = Record<string, string | string[] | undefined>;

function one(q: Query, k: string): string | undefined {
  const v = q[k];
  return Array.isArray(v) ? v[0] : v;
}

export default function ProductSearchPage({ params, searchParams }: PageProps<"/search/[product]">) {
  return (
    <Suspense fallback={<SearchFormFallback />}>
      <Page params={params} searchParams={searchParams} />
    </Suspense>
  );
}

async function Page({ params, searchParams }: { params: Promise<{ product: string }>; searchParams: Promise<Query> }) {
  const m = productMeta((await params).product);
  if (!m) notFound();
  const q = await searchParams;
  const defaults: StayDefaults = Object.fromEntries(
    ["location", "start_date", "end_date", "adults", "children", "rooms"].map((k) => [k, one(q, k)]),
  );
  return (
    <>
      <section className="card p-6"><StaySearchForm product={m.key} defaults={defaults} /></section>
      <Suspense fallback={<p className="text-sm text-slate-500">Searching…</p>}>
        <Results m={m} q={q} />
      </Suspense>
    </>
  );
}

function Empty({ title, text }: { title: string; text: string }) {
  return (
    <div className="rounded-2xl border border-dashed bg-white p-10 text-center">
      <p className="font-semibold text-slate-900">{title}</p>
      <p className="mt-1 text-sm text-slate-500">{text}</p>
    </div>
  );
}

async function Results({ m, q }: { m: ProductMeta; q: Query }) {
  const location = one(q, "location");
  const start = one(q, "start_date");
  const end = one(q, "end_date");
  if (!location || !start || !end) return <Empty title="Where to?" text={`Enter a place and dates above.`} />;
  const api = await serverApi({ storefront: true });
  const { data, error } = await api.POST("/v1/products/{product}/search", {
    params: { path: { product: m.key } },
    body: { location, start_date: start, end_date: end, adults: Number(one(q, "adults") ?? 2),
            children: Number(one(q, "children") ?? 0), rooms: Number(one(q, "rooms") ?? 1) },
  });
  if (error || !data) {
    const code = (error as { code?: string } | undefined)?.code;
    return code === "product_disabled"
      ? <Empty title="Not available here" text={`${m.tab} are not sold on this site.`} />
      : <Empty title="Search failed" text="Check the place and dates and try again." />;
  }
  if (data.offers.length === 0) return <Empty title="Nothing found" text="Try other dates or a nearby place." />;
  return (
    <section className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-xl font-semibold text-slate-900">{m.tab} · {location.toUpperCase()}</h2>
        <p className="text-sm text-slate-500">
          <span className="font-semibold text-slate-700">{data.offers.length}</span> options · prices include taxes and fees
        </p>
      </div>
      {data.offers.map((o) => <OfferCard key={o.id} offer={o} m={m} />)}
    </section>
  );
}

function OfferCard({ offer, m }: { offer: Schemas["ProductOfferOut"]; m: ProductMeta }) {
  return (
    <article className="grid overflow-hidden rounded-2xl border bg-white md:grid-cols-[1fr_14rem]">
      <div className="p-5 sm:px-7"><StaySummary offer={offer} m={m} /></div>
      <div className="flex flex-col justify-center gap-3 border-t bg-slate-50/70 p-5 md:border-l md:border-t-0 md:text-right">
        <div className="text-3xl font-semibold tabular-nums text-slate-900">
          {money(offer.price.total_amount, offer.price.currency)}
        </div>
        <span className={`self-start rounded-full px-2 py-0.5 text-xs md:self-end ${offer.refundable ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-600"}`}>
          {offer.refundable ? "Free cancellation" : "Non-refundable"}
        </span>
        <Link href={`/reserve/${m.key}/${offer.id}`}
              className="rounded-xl bg-brand px-4 py-2.5 text-center text-sm font-semibold text-white">Select →</Link>
      </div>
    </article>
  );
}
