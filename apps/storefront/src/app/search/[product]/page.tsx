import { serverApi, type Schemas } from "@flyzenia/web-core/server";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { StaySearchForm, type StayDefaults } from "@/components/product-search";
import { SearchFormFallback } from "@/components/search-form";
import { ResultPhoto } from "@/components/result-photo";
import { StaySummary } from "@/components/stay-summary";
import { day, money } from "@/lib/format";
import { productMeta, type ProductMeta } from "@/lib/products";
import { carPhoto, hotelPhoto } from "@/lib/result-photos";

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
    ["location", "start_date", "end_date", "adults", "children", "rooms", "child_ages", "end_location", "start_time",
     "end_time", "driver_age"].map((k) => [k, one(q, k)]),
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
            children: Number(one(q, "children") ?? 0), rooms: Number(one(q, "rooms") ?? 1),
            child_ages: (one(q, "child_ages") ?? "").split(",").filter(Boolean).map(Number),
            end_location: one(q, "end_location") ?? null, start_time: one(q, "start_time") ?? "10:00",
            end_time: one(q, "end_time") ?? "10:00", driver_age: Number(one(q, "driver_age") ?? 30) },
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
        <h2 className="text-xl font-semibold text-slate-900">
          {m.tab} · {location.toUpperCase()}{one(q, "end_location") ? ` → ${one(q, "end_location")!.toUpperCase()}` : ""}
        </h2>
        <p className="text-sm text-slate-500">
          <span className="font-semibold text-slate-700">{data.offers.length}</span> options · prices include taxes and fees
        </p>
      </div>
      {m.key === "hotel"
        ? groupByHotel(data.offers).map((rooms) => <HotelCard key={rooms[0].id} rooms={rooms} m={m} />)
        : data.offers.map((o) => <OfferCard key={o.id} offer={o} m={m} />)}
    </section>
  );
}

function OfferCard({ offer, m }: { offer: Schemas["ProductOfferOut"]; m: ProductMeta }) {
  const car = m.key === "car";
  return (
    <article className={`grid overflow-hidden rounded-2xl border bg-white ${car ? "md:grid-cols-[14rem_1fr_14rem]" : "md:grid-cols-[1fr_14rem]"}`}>
      {car && <ResultPhoto photo={carPhoto(offer)} alt={offer.name} stockLabel="Example of this car type" className="h-44 md:h-full md:min-h-40" />}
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

type Offer = Schemas["ProductOfferOut"];

/** A hotel's rooms and rates together (offers sharing the `hotel_id` fact), cheapest hotel first. */
function groupByHotel(offers: Offer[]): Offer[][] {
  const groups = new Map<string, Offer[]>();
  for (const o of offers) {
    const key = String(o.facts.hotel_id ?? `${o.name}|${o.location}`);
    groups.set(key, [...(groups.get(key) ?? []), o]);
  }
  return [...groups.values()]
    .map((g) => g.sort((a, b) => Number(a.price.total_amount) - Number(b.price.total_amount)))
    .sort((a, b) => Number(a[0].price.total_amount) - Number(b[0].price.total_amount));
}

function HotelCard({ rooms, m }: { rooms: Offer[]; m: ProductMeta }) {
  const first = rooms[0];
  const stars = Number(first.facts.stars ?? 0);
  return (
    <article className="overflow-hidden rounded-2xl border bg-white">
      <div className="flex flex-col gap-4 p-5 sm:flex-row sm:px-7">
        <ResultPhoto photo={hotelPhoto(first)} alt={first.name} stockLabel="Illustrative photo"
                     className="h-44 shrink-0 rounded-xl sm:h-32 sm:w-48" />
        <div className="flex flex-1 flex-wrap items-baseline justify-between gap-2">
        <div>
          <h3 className="text-lg font-semibold text-slate-900">
            {first.name} {stars > 0 && <span className="text-amber-500" aria-label={`${stars} stars`}>{"★".repeat(stars)}</span>}
          </h3>
          <p className="text-sm text-slate-600">{String(first.facts.area ?? first.facts.address ?? first.location_name)}</p>
          <p className="text-sm text-slate-600">{m.start} {day(first.start_at)} · {m.end} {day(first.end_at)}</p>
        </div>
        <p className="text-sm text-slate-500">from <span className="text-xl font-semibold text-slate-900">
          {money(first.price.total_amount, first.price.currency)}</span></p>
        </div>
      </div>
      <ul className="divide-y border-t">
        {rooms.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center gap-3 px-5 py-3 sm:px-7">
            <div className="min-w-0 flex-1">
              <div className="font-medium text-slate-900">{String(r.facts.room ?? r.category)}</div>
              <div className="flex flex-wrap gap-1.5 text-xs">
                {r.facts.board != null && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-600">{String(r.facts.board)}</span>}
                <span className={`rounded-full px-2 py-0.5 ${r.refundable ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-600"}`}>
                  {r.refundable ? "Free cancellation" : "Non-refundable"}
                </span>
                {r.facts.pay_at_hotel != null && <span className="rounded-full bg-amber-50 px-2 py-0.5 text-amber-800">+ {String(r.facts.pay_at_hotel)} at the hotel</span>}
              </div>
            </div>
            <div className="text-lg font-semibold tabular-nums text-slate-900">{money(r.price.total_amount, r.price.currency)}</div>
            <Link href={`/reserve/${m.key}/${r.id}`} className="rounded-xl bg-brand px-4 py-2 text-sm font-semibold text-white">Select</Link>
          </li>
        ))}
      </ul>
    </article>
  );
}
