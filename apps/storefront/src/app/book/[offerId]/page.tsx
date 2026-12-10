import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { JourneyRow } from "@/components/journey";
import { money } from "@/lib/format";
import { BookingForm } from "./booking-form";

export default function BookPage({ params }: PageProps<"/book/[offerId]">) {
  return (
    <Suspense fallback={<p className="text-gray-500">Checking the latest price with the airline…</p>}>
      <Checkout params={params} />
    </Suspense>
  );
}

async function Checkout({ params }: { params: Promise<{ offerId: string }> }) {
  const { offerId } = await params;
  const api = await serverApi({ storefront: true });
  const { data: me } = await api.GET("/v1/me");
  if (!me) redirect(`/login?next=/book/${offerId}`);

  const { data: offer } = await api.GET("/v1/flights/offers/{offer_id}", { params: { path: { offer_id: offerId } } });
  if (!offer) {
    return (
      <div className="rounded-xl border bg-white p-6">
        <p>This fare is no longer available.</p>
        <Link href="/" className="text-sky-700 underline">Search again</Link>
      </div>
    );
  }
  return (
    <>
      <section className="flex flex-col gap-4 rounded-xl border bg-white p-6 shadow-sm">
        <h1 className="text-2xl font-semibold">Review and book</h1>
        {offer.journeys.map((j, i) => <JourneyRow key={i} journey={j} />)}
        <div className="flex justify-between border-t pt-3 text-sm">
          <span>{offer.fare.brand} · {offer.fare.refundable ? "refundable with fee" : "non-refundable"} ·{" "}
            {offer.fare.checked_bags} checked bag</span>
          <span>
            Fare {money(offer.price.fare_amount, offer.price.currency)} + fees{" "}
            {money(offer.price.fees_amount, offer.price.currency)} ={" "}
            <strong>{money(offer.price.total_amount, offer.price.currency)}</strong>
          </span>
        </div>
        {offer.price_changed && offer.previous_total && (
          <p role="alert" className="rounded bg-amber-50 p-3 text-sm text-amber-800">
            The price changed from {money(offer.previous_total, offer.price.currency)} since your search.
          </p>
        )}
      </section>
      <BookingForm offerId={offer.id} total={offer.price.total_amount} currency={offer.price.currency}
                   passengers={offer.passengers} email={me.email ?? ""} actionKey={newActionKey()} />
    </>
  );
}
