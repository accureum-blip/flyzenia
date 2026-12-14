import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { BookForm } from "@/components/book-form";
import { STAY_LABELS, type StayProduct } from "@/lib/stay";
import { money, when } from "@/lib/format";
import { requireMe } from "@/lib/session";
import { DeskRefused, Loading, one, type Query } from "../../../../../desk/ui";
import { CustomerPicker, NewCustomer } from "../../../customer";

const PRODUCTS: StayProduct[] = ["hotel", "car", "cruise"];

export default function StayOfferPage({ params, searchParams }: PageProps<"/brand/desk/book/[product]/[offerId]">) {
  return <Suspense fallback={<Loading />}><Offer params={params} searchParams={searchParams} /></Suspense>;
}

async function Offer({ params, searchParams }: { params: Promise<{ product: string; offerId: string }>; searchParams: Promise<Query> }) {
  const { product: raw, offerId } = await params;
  const product = PRODUCTS.find((p) => p === raw);
  if (!product) notFound();
  const customerId = one(await searchParams, "customer");
  const [me, api] = await Promise.all([requireMe(), serverApi()]);
  // Re-checks with the supplier: the total shown here is what the booking is checked against.
  const { data: o, error } = await api.GET("/v1/products/{product}/offers/{offer_id}", {
    params: { path: { product, offer_id: offerId } },
  });
  if (!o) {
    if ((error as { status?: number } | undefined)?.status === 403) return <DeskRefused error={error} />;
    return <p className="text-sm">This offer has expired. <Link href={`/brand/desk?product=${product}`} className="font-medium text-indigo-600 hover:underline">Search again</Link>.</p>;
  }
  const here = `/brand/desk/book/${product}/${offerId}`;
  const m = STAY_LABELS[product];
  const guests = Object.entries(o.guests).filter(([, n]) => n > 0).map(([t, n]) => `${n} ${t}${n > 1 ? "s" : ""}`).join(", ");
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">{o.name}</h1>
      <section className="flex max-w-4xl flex-col gap-2 rounded-lg border p-4 text-sm">
        <div className="text-slate-600">{o.category} · {o.location_name}{o.end_location ? ` → ${o.end_location}` : ""}</div>
        <div>{m.start}: {when(o.start_at)} · {m.end}: {when(o.end_at)} · {guests}</div>
        {o.features.length > 0 && <div className="text-slate-600">{o.features.join(" · ")}</div>}
        <div className="text-slate-600">{o.cancellation_policy}</div>
        <div className="flex justify-between">
          <span className="text-slate-500">{o.refundable ? "Free cancellation" : "Non-refundable"} · price held until {when(o.expires_at)} UTC</span>
          <span className="text-lg font-semibold">{money(o.price.total_amount, o.price.currency)}</span>
        </div>
        {o.deposit && (
          <p className="text-slate-600">
            The customer pays a deposit of {money(o.deposit.amount, o.price.currency)} by card now, and the balance of{" "}
            {money(o.deposit.balance_amount, o.price.currency)} by {when(o.deposit.balance_due_at)}.
          </p>
        )}
        {o.price_changed && (
          <p role="alert" className="text-amber-700">
            The supplier changed the price from {money(o.previous_total, o.price.currency)} to {money(o.price.total_amount, o.price.currency)}.
          </p>
        )}
      </section>
      {customerId ? (
        <Customer tenantId={me.tenant_id} product={product} offerId={offerId} customerId={customerId} total={o.price.total_amount}
                  currency={o.price.currency} guests={o.guests} here={here} />
      ) : (
        <section className="flex max-w-4xl flex-col gap-4">
          <h2 className="font-semibold">Who is this for?</h2>
          <Suspense fallback={<Loading />}><CustomerPicker /></Suspense>
          <NewCustomer tenantId={me.tenant_id} returnTo={here} />
        </section>
      )}
    </div>
  );
}

async function Customer({ tenantId, product, offerId, customerId, total, currency, guests, here }: {
  tenantId: string; product: StayProduct; offerId: string; customerId: string; total: string; currency: string;
  guests: Record<string, number>; here: string;
}) {
  const api = await serverApi();
  const { data: c } = await api.GET("/v1/admin/customers/{customer_id}", { params: { path: { customer_id: customerId } } });
  if (!c) return <p className="text-sm text-red-600">Customer not found. <Link href={here} className="underline">Choose another</Link>.</p>;
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm">
        Customer: <Link href={`/customers/${c.id}`} className="font-medium text-indigo-600 hover:underline">{c.full_name}</Link>
        {c.email ? ` · ${c.email}` : ""} · <Link href={here} className="text-slate-500 underline">change</Link>
      </p>
      <h2 className="font-semibold">Book</h2>
      <BookForm offerId={offerId} customerId={c.id} customerEmail={c.email ?? null} total={total} currency={currency}
                passengers={guests} travellers={c.travellers} actionKey={newActionKey()} agencyTenantId={tenantId} product={product} />
    </div>
  );
}
