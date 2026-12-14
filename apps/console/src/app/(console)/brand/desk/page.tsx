import { type Schemas, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { DeskSearchFallback, DeskSearchForm, type SearchDefaults } from "@/components/desk-search-form";
import { DeskStaySearch } from "@/components/desk-stay-search";
import type { StayDefaults, StayProduct } from "@/lib/stay";
import { OfferResults } from "@/components/offer-results";
import { money, when } from "@/lib/format";
import { requireMe } from "@/lib/session";
import { DeskRefused, Loading, one, type Query } from "../../desk/ui";

const TABS = [
  { product: "flight", setting: "flights", label: "Flights" },
  { product: "hotel", setting: "hotels", label: "Hotels" },
  { product: "car", setting: "cars", label: "Cars" },
  { product: "cruise", setting: "cruises", label: "Cruises" },
] as const;
type Tab = (typeof TABS)[number]["product"];

/** The agency's own staff search with their storefront's prices and book for a customer. */
export default function AgencyDeskPage({ searchParams }: PageProps<"/brand/desk">) {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Agent desk</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Book for a customer by phone or in person. Prices are the ones on your website. After booking, send the customer a
          link to pay by card on your site; tickets and vouchers are issued once they pay (for cruises, the deposit).
        </p>
      </div>
      <Suspense fallback={<DeskSearchFallback />}><Desk searchParams={searchParams} /></Suspense>
    </div>
  );
}

const FLIGHT_KEYS = ["origin", "destination", "departure_date", "return_date", "adults", "children", "infants", "cabin", "customer"] as const;
const STAY_KEYS = ["location", "start_date", "end_date", "adults", "children", "rooms", "child_ages", "end_location", "start_time",
  "end_time", "driver_age", "customer"] as const;

async function Desk({ searchParams }: { searchParams: Promise<Query> }) {
  const [q, me, api] = await Promise.all([searchParams, requireMe(), serverApi()]);
  const { data: brand } = await api.GET("/v1/tenants/{tenant_id}", { params: { path: { tenant_id: me.tenant_id } } });
  const sold = brand?.settings.products ?? ["flights"];
  const tabs = TABS.filter((t) => sold.includes(t.setting));
  const tab: Tab = tabs.find((t) => t.product === one(q, "product"))?.product ?? tabs[0]?.product ?? "flight";
  const customer = one(q, "customer");
  return (
    <div className="flex flex-col gap-6">
      {tabs.length > 1 && (
        <nav className="flex gap-2 text-sm">
          {tabs.map((t) => (
            <Link key={t.product} href={`/brand/desk?product=${t.product}${customer ? `&customer=${customer}` : ""}`}
              className={`rounded-full px-3 py-1 ${t.product === tab ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"}`}>
              {t.label}
            </Link>
          ))}
        </nav>
      )}
      {tab === "flight" ? (
        <>
          <DeskSearchForm defaults={pick(q, FLIGHT_KEYS) as SearchDefaults} basePath="/brand/desk" />
          <Suspense fallback={<Loading />}>
            <OfferResults q={q} offerPath="/brand/desk/offer" hint="Prices are your website's, in your default currency, with your markup and fees." />
          </Suspense>
        </>
      ) : (
        <>
          <DeskStaySearch key={tab} product={tab} defaults={pick(q, STAY_KEYS) as StayDefaults} basePath="/brand/desk" />
          {one(q, "location") && <Suspense fallback={<Loading />}><StayResults product={tab} q={q} /></Suspense>}
        </>
      )}
    </div>
  );
}

function pick(q: Query, keys: readonly string[]) {
  return Object.fromEntries(keys.map((k) => [k, one(q, k)]).filter(([, v]) => v));
}

async function StayResults({ product, q }: { product: StayProduct; q: Query }) {
  const api = await serverApi();
  const ages = (one(q, "child_ages") ?? "").split(",").filter(Boolean).map(Number);
  const { data, error } = await api.POST("/v1/products/{product}/search", {
    params: { path: { product } },
    body: {
      location: one(q, "location") ?? "", start_date: one(q, "start_date") ?? "", end_date: one(q, "end_date") ?? "",
      adults: Number(one(q, "adults") ?? 1), children: Number(one(q, "children") ?? 0), rooms: Number(one(q, "rooms") ?? 1),
      child_ages: ages, end_location: one(q, "end_location") ?? null, start_time: one(q, "start_time") ?? "10:00",
      end_time: one(q, "end_time") ?? "10:00", driver_age: Number(one(q, "driver_age") ?? 30),
    },
  });
  if (!data) return <DeskRefused error={error} />;
  if (!data.offers.length) return <p className="text-sm text-slate-500">Nothing available for these dates. Try other dates or a nearby place.</p>;
  const customer = one(q, "customer");
  return (
    <div className="flex max-w-5xl flex-col gap-3 text-sm">
      <p className="text-xs text-slate-500">Prices are your website&apos;s, in {data.currency}, with your markup and fees.</p>
      {data.offers.map((o) => <StayOffer key={o.id} o={o} href={`/brand/desk/book/${product}/${o.id}${customer ? `?customer=${customer}` : ""}`} />)}
    </div>
  );
}

function StayOffer({ o, href }: { o: Schemas["ProductOfferOut"]; href: string }) {
  return (
    <div className="flex flex-wrap items-center gap-4 rounded-lg border p-3">
      <div className="min-w-64 flex-1">
        <div className="font-medium">{o.name} <span className="font-normal text-slate-500">· {o.category}</span></div>
        <div className="text-slate-600">{o.location_name}{o.end_location ? ` → ${o.end_location}` : ""} · {when(o.start_at)} → {when(o.end_at)}</div>
        <div className="text-xs text-slate-500">
          {o.refundable ? "Free cancellation" : "Non-refundable"}{o.features.length ? ` · ${o.features.slice(0, 4).join(" · ")}` : ""}
        </div>
      </div>
      <div className="text-right">
        <div className="text-lg font-semibold">{money(o.price.total_amount, o.price.currency)}</div>
        {o.deposit && <div className="text-xs text-slate-500">deposit {money(o.deposit.amount, o.price.currency)} now</div>}
      </div>
      <Link href={href} className="rounded-lg bg-slate-900 px-3 py-1.5 text-white">Select</Link>
    </div>
  );
}
