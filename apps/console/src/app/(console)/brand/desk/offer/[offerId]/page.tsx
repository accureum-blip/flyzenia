import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { BookForm } from "@/components/book-form";
import { JourneyRow } from "@/components/journey";
import { money, when } from "@/lib/format";
import { requireMe } from "@/lib/session";
import { DeskRefused, Loading, one, type Query } from "../../../../desk/ui";
import { CustomerPicker, NewCustomer } from "../../customer";

export default function AgencyOfferPage({ params, searchParams }: PageProps<"/brand/desk/offer/[offerId]">) {
  return <Suspense fallback={<Loading />}><Offer params={params} searchParams={searchParams} /></Suspense>;
}

async function Offer({ params, searchParams }: { params: Promise<{ offerId: string }>; searchParams: Promise<Query> }) {
  const { offerId } = await params;
  const customerId = one(await searchParams, "customer");
  const [me, api] = await Promise.all([requireMe(), serverApi()]);
  // Re-prices with the airline: the total shown here is what the booking is checked against.
  const { data: o, error } = await api.GET("/v1/flights/offers/{offer_id}", { params: { path: { offer_id: offerId } } });
  if (!o) {
    if ((error as { status?: number } | undefined)?.status === 403) return <DeskRefused error={error} />;
    return <p className="text-sm">This offer has expired. <Link href="/brand/desk" className="font-medium text-indigo-600 hover:underline">Search again</Link>.</p>;
  }
  const here = `/brand/desk/offer/${offerId}`;
  const pax = Object.entries(o.passengers).filter(([, n]) => n > 0).map(([t, n]) => `${n} ${t}`).join(", ");
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Selected flights</h1>
      <section className="flex max-w-4xl flex-col gap-3 rounded-lg border p-4">
        {o.journeys.map((j, i) => <JourneyRow key={i} journey={j} />)}
        <div className="flex justify-between text-sm">
          <span className="text-slate-500">{o.fare.brand} · {o.fare.refundable ? "refundable" : "non-refundable"} · {pax} · offer held until {when(o.expires_at)} UTC</span>
          <span className="text-lg font-semibold">{money(o.price.total_amount, o.price.currency)}</span>
        </div>
        {o.price_changed && (
          <p role="alert" className="text-sm text-amber-700">
            The airline changed the price from {money(o.previous_total, o.price.currency)} to {money(o.price.total_amount, o.price.currency)}.
          </p>
        )}
      </section>
      {customerId ? (
        <Customer tenantId={me.tenant_id} offerId={offerId} customerId={customerId} total={o.price.total_amount}
                  currency={o.price.currency} passengers={o.passengers} />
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

async function Customer({ tenantId, offerId, customerId, total, currency, passengers }: {
  tenantId: string; offerId: string; customerId: string; total: string; currency: string; passengers: Record<string, number>;
}) {
  const api = await serverApi();
  const { data: c } = await api.GET("/v1/admin/customers/{customer_id}", { params: { path: { customer_id: customerId } } });
  if (!c) return <p className="text-sm text-red-600">Customer not found. <Link href={`/brand/desk/offer/${offerId}`} className="underline">Choose another</Link>.</p>;
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm">
        Customer: <Link href={`/customers/${c.id}`} className="font-medium text-indigo-600 hover:underline">{c.full_name}</Link>
        {c.email ? ` · ${c.email}` : ""} · <Link href={`/brand/desk/offer/${offerId}`} className="text-slate-500 underline">change</Link>
      </p>
      <h2 className="font-semibold">Book</h2>
      <BookForm offerId={offerId} customerId={c.id} customerEmail={c.email ?? null} total={total} currency={currency}
                passengers={passengers} travellers={c.travellers} actionKey={newActionKey()} agencyTenantId={tenantId} />
    </div>
  );
}
