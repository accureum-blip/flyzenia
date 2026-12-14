import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { continueAsGuest } from "@/app/book/[offerId]/actions";
import { StaySummary } from "@/components/stay-summary";
import { day, money } from "@/lib/format";
import { productMeta } from "@/lib/products";
import { NO_PROMO } from "@/lib/promo";
import { quotePromo } from "@/lib/promo-actions";
import { hotelGallery } from "@/lib/result-photos";
import { ReserveForm } from "./reserve-form";

export default function ReservePage({ params }: PageProps<"/reserve/[product]/[offerId]">) {
  return (
    <Suspense fallback={<p className="text-slate-500">Checking the latest price…</p>}>
      <Checkout params={params} />
    </Suspense>
  );
}

async function Checkout({ params }: { params: Promise<{ product: string; offerId: string }> }) {
  const { product, offerId } = await params;
  const m = productMeta(product);
  if (!m) notFound();
  const next = `/reserve/${m.key}/${offerId}`;
  const api = await serverApi({ storefront: true });
  const { data: me } = await api.GET("/v1/me");
  if (!me) {
    return (
      <section className="grid gap-4 md:grid-cols-2">
        <div className="flex flex-col gap-3 card p-6">
          <h1 className="text-xl font-semibold">Sign in</h1>
          <Link href={`/login?next=${encodeURIComponent(next)}`}
                className="self-start rounded-lg bg-brand px-5 py-2.5 font-medium text-white">Sign in or create an account</Link>
        </div>
        <form action={continueAsGuest} className="flex flex-col gap-3 card p-6">
          <input type="hidden" name="next" value={next} />
          <h2 className="text-xl font-semibold">Continue as a guest</h2>
          <button className="self-start rounded-lg border border-brand px-5 py-2.5 font-medium text-brand">Book as a guest</button>
        </form>
      </section>
    );
  }
  const { data: offer } = await api.GET("/v1/products/{product}/offers/{offer_id}", {
    params: { path: { product: m.key, offer_id: offerId } },
  });
  if (!offer) {
    return (
      <div className="card p-6">
        <p>This {m.unit} is no longer available.</p>
        <Link href="/" className="text-brand underline">Search again</Link>
      </div>
    );
  }
  // The website's automatic offer for this trip, if any (none on agency websites).
  const promo = await quotePromo(offer.id, m.key, null);
  const gallery = m.key === "hotel" ? hotelGallery(offer) : [];
  return (
    <>
      <section className="flex flex-col gap-4 card p-6">
        <h1 className="text-3xl font-semibold">Review and book</h1>
        {gallery.length > 0 && <Gallery photos={gallery} name={offer.name} />}
        <StaySummary offer={offer} m={m} />
        <p className="text-sm text-slate-600">{offer.cancellation_policy}</p>
        {offer.facts.pay_at_hotel != null && (
          <p className="text-sm text-amber-800">Payable at the hotel on arrival: {String(offer.facts.pay_at_hotel)}</p>
        )}
        {offer.facts.rate_comments != null && (
          <div className="rounded-lg bg-slate-50 p-3 text-sm text-slate-600">
            <div className="mb-1 font-medium text-slate-800">Important information from the hotel</div>
            <p className="whitespace-pre-line">{String(offer.facts.rate_comments)}</p>
          </div>
        )}
        <div className="flex justify-end border-t pt-3 text-sm">
          <span>Total <strong>{money(offer.price.total_amount, offer.price.currency)}</strong> incl. taxes and fees</span>
        </div>
        {offer.deposit && (
          <div className="grid gap-1 rounded-lg bg-brand-soft p-3 text-sm text-slate-700 sm:grid-cols-2">
            <span>Pay now: deposit <strong>{money(offer.deposit.amount, offer.price.currency)}</strong></span>
            <span className="sm:text-right">
              Balance <strong>{money(offer.deposit.balance_amount, offer.price.currency)}</strong> due by {day(offer.deposit.balance_due_at)}
            </span>
            <span className="text-xs text-slate-500 sm:col-span-2">
              We remind you a week before. Your cabin is confirmed now; vouchers follow once the balance is paid.
            </span>
          </div>
        )}
        {offer.price_changed && offer.previous_total && (
          <p role="alert" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-800">
            The price changed from {money(offer.previous_total, offer.price.currency)} since your search.
          </p>
        )}
      </section>
      <ReserveForm promo={promo.error ? NO_PROMO : promo} product={m.key} offerId={offer.id} total={offer.price.total_amount} currency={offer.price.currency}
                   guests={offer.guests} email={me.email ?? ""} actionKey={newActionKey()}
                   deposit={offer.deposit?.amount} />
    </>
  );
}

/** The hotel's own photos from the supplier: the main one large, up to four more beside it. */
function Gallery({ photos, name }: { photos: string[]; name: string }) {
  const [main, ...rest] = photos;
  return (
    <div className={`grid gap-2 overflow-hidden rounded-xl ${rest.length ? "sm:grid-cols-[2fr_1fr]" : ""}`}>
      {/* Supplier photos come from the supplier's own servers. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={main} alt={name} className="h-56 w-full object-cover sm:h-72" />
      {rest.length > 0 && (
        <div className="hidden grid-cols-2 gap-2 sm:grid">
          {rest.slice(0, 4).map((src, i) => (
            // eslint-disable-next-line @next/next/no-img-element
            <img key={src} src={src} alt={`${name}, photo ${i + 2}`} loading="lazy" className="h-[8.75rem] w-full object-cover" />
          ))}
        </div>
      )}
    </div>
  );
}
