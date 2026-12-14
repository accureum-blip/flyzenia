import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { FareRulesList } from "@/components/fare-rules";
import { JourneyRow } from "@/components/journey";
import { money } from "@/lib/format";
import { NO_PROMO } from "@/lib/promo";
import { quotePromo } from "@/lib/promo-actions";
import { continueAsGuest } from "./actions";
import { BookingForm } from "./booking-form";

export default function BookPage({ params }: PageProps<"/book/[offerId]">) {
  return (
    <Suspense fallback={<p className="text-slate-500">Checking the latest price with the airline…</p>}>
      <Checkout params={params} />
    </Suspense>
  );
}

async function Checkout({ params }: { params: Promise<{ offerId: string }> }) {
  const { offerId } = await params;
  const api = await serverApi({ storefront: true });
  const { data: me } = await api.GET("/v1/me");
  if (!me) return <SignInOrGuest offerId={offerId} />;

  const [{ data: offer }, { data: saved }, { data: extras }] = await Promise.all([
    api.GET("/v1/flights/offers/{offer_id}", { params: { path: { offer_id: offerId } } }),
    api.GET("/v1/me/travellers"),
    api.GET("/v1/flights/offers/{offer_id}/extras", { params: { path: { offer_id: offerId } } }),
  ]);
  if (!offer) {
    return (
      <div className="card p-6">
        <p>This fare is no longer available.</p>
        <Link href="/" className="text-brand underline">Search again</Link>
      </div>
    );
  }
  // The website's automatic offer for this trip, if any (none on agency websites).
  const promo = await quotePromo(offer.id, "flight", null);
  return (
    <>
      <section className="flex flex-col gap-4 card p-6">
        <h1 className="text-3xl font-semibold">Review and book</h1>
        {offer.journeys.map((j, i) => <JourneyRow key={i} journey={j} />)}
        <div className="flex justify-between border-t pt-3 text-sm">
          <span>{offer.fare.brand} · {offer.fare.refundable ? "refundable" : "non-refundable"} ·{" "}
            {offer.fare.checked_bags} checked bag{offer.fare.checked_bags === 1 ? "" : "s"}</span>
          <span>
            Fare {money(offer.price.fare_amount, offer.price.currency)} + fees{" "}
            {money(offer.price.fees_amount, offer.price.currency)} ={" "}
            <strong>{money(offer.price.total_amount, offer.price.currency)}</strong>
          </span>
        </div>
        <div className="rounded-xl bg-slate-50 p-4 text-sm">
          <h2 className="mb-2 font-semibold text-slate-900">Fare rules</h2>
          <FareRulesList fare={offer.fare} currency={offer.price.currency} />
        </div>
        {offer.price_changed && offer.previous_total && (
          <p role="alert" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-800">
            The price changed from {money(offer.previous_total, offer.price.currency)} since your search.
          </p>
        )}
      </section>
      <BookingForm offerId={offer.id} total={offer.price.total_amount} currency={offer.price.currency}
                   passengers={offer.passengers} email={me.email ?? ""} actionKey={newActionKey()} guest={me.is_guest}
                   extras={extras ?? null} journeys={offer.journeys.length} promo={promo.error ? NO_PROMO : promo}
                   saved={(saved ?? []).map((t) => ({
                     id: t.id,
                     label: `${t.given_name} ${t.family_name}${t.date_of_birth ? ` · born ${t.date_of_birth}` : ""}${t.document_number_masked ? ` · passport ${t.document_number_masked}` : ""}`,
                   }))} />
    </>
  );
}

function SignInOrGuest({ offerId }: { offerId: string }) {
  const next = `/book/${offerId}`;
  return (
    <section className="grid gap-4 md:grid-cols-2">
      <div className="flex flex-col gap-3 card p-6">
        <h1 className="text-xl font-semibold">Sign in</h1>
        <p className="text-sm text-slate-600">Book faster with your saved travellers, and see all your trips in one place.</p>
        <Link href={`/login?next=${encodeURIComponent(next)}`}
              className="self-start rounded-lg bg-brand px-5 py-2.5 font-medium text-white">Sign in or create an account</Link>
      </div>
      <form action={continueAsGuest} className="flex flex-col gap-3 card p-6">
        <input type="hidden" name="next" value={next} />
        <h2 className="text-xl font-semibold">Continue as a guest</h2>
        <p className="text-sm text-slate-600">
          No account needed. We email your confirmation, and you can find your booking any time with its reference and your email address.
        </p>
        <button className="self-start rounded-lg border border-brand px-5 py-2.5 font-medium text-brand hover:bg-brand-soft">Book as a guest</button>
      </form>
    </section>
  );
}
