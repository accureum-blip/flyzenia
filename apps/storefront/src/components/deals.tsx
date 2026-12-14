import { serverApi, type Schemas } from "@flyzenia/web-core/server";
import Image from "next/image";
import { money } from "@/lib/format";

const PRODUCT: Record<string, string> = { flight: "flights", hotel: "hotels", car: "car rentals", cruise: "cruises" };
/** A photo for one of the promotion's products, varied across cards (public/images/offers; Unsplash, free licence). */
const PHOTO: Record<string, string> = { flight: "flight", hotel: "hotel", car: "car", cruise: "cruise" };

function headline(d: Schemas["PublicOffer"]): string {
  return d.kind === "percent" ? `${Number(d.value)}% off` : `${money(d.value, d.currency ?? "USD")} off`;
}

function terms(d: Schemas["PublicOffer"]): string {
  const parts = [d.products.length === 4 ? "All trips" : d.products.map((p) => PRODUCT[p] ?? p).join(", ")];
  if (d.origins.length) parts.push(`from ${d.origins.join(", ")}`);
  if (d.destinations.length) parts.push(`to ${d.destinations.join(", ")}`);
  if (d.travel_from || d.travel_to) {
    const f = (v: string) => new Date(v).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
    parts.push(`travel ${d.travel_from ? f(d.travel_from) : "now"} – ${d.travel_to ? f(d.travel_to) : "any time"}`);
  }
  if (d.first_booking_only) parts.push("first booking");
  if (d.ends_at) parts.push(`book by ${new Date(d.ends_at).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })}`);
  return parts.join(" · ");
}

/** Promo codes and offers the platform features on its own website (agency websites get none). */
export async function Deals() {
  const api = await serverApi({ storefront: true });
  const { data } = await api.GET("/v1/promotions/offers");
  if (!data?.length) return null;
  return (
    <section className="flex flex-col gap-5">
      <div>
        <span className="text-xs font-semibold uppercase tracking-widest text-brand">Deals</span>
        <h2 className="text-2xl font-semibold text-slate-900 sm:text-3xl">Promo codes &amp; offers</h2>
        <p className="text-sm text-slate-500">Enter the code at checkout. Offers without a code are taken off automatically.</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {data.slice(0, 6).map((d, i) => (
          <div key={`${d.code}-${d.name}`} className="flex flex-col overflow-hidden rounded-2xl border border-dashed border-brand/40 bg-white shadow-sm">
            <div className="relative h-36 overflow-hidden bg-brand-soft">
              <Image src={`/images/offers/${PHOTO[d.products[i % d.products.length]] ?? "flight"}.jpg`} alt="" fill
                     sizes="(min-width: 1024px) 380px, (min-width: 640px) 50vw, 100vw" className="object-cover" />
              <div className="absolute inset-0 bg-gradient-to-t from-black/65 via-black/15 to-transparent" />
              <span className="absolute bottom-3 left-4 text-3xl font-bold text-white drop-shadow">{headline(d)}</span>
            </div>
            <div className="flex flex-1 flex-col gap-2 bg-brand-soft/40 p-5">
              <span className="font-semibold text-slate-900">{d.name}</span>
              {d.description && <span className="text-sm text-slate-600">{d.description}</span>}
              <span className="text-xs text-slate-500">{terms(d)}</span>
              <span className="mt-auto pt-1">
                {d.code
                  ? <span className="rounded-lg bg-white px-3 py-1.5 font-mono text-sm font-semibold tracking-wider text-slate-900 shadow-xs ring-1 ring-slate-200">{d.code}</span>
                  : <span className="rounded-full bg-white px-3 py-1 text-xs font-medium text-brand ring-1 ring-brand/30">Applied automatically</span>}
              </span>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
