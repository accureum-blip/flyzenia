import Image from "next/image";
import Link from "next/link";

function inDays(days: number): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** The next Friday at least `min` days away, for weekend trips. */
function nextFriday(min: number): number {
  const d = new Date();
  for (let i = min; i < min + 7; i++) {
    d.setTime(Date.now() + i * 86400000);
    if (d.getUTCDay() === 5) return i;
  }
  return min;
}

interface Offer {
  product: string;
  tag: string;
  title: string;
  text: string;
  cta: string;
  href: string;
  art: string;
  /** Photo in public/images/offers (Unsplash, free licence). */
  photo: string;
}

/** Ready-made trips on the home page: each card runs a real search with sensible dates, priced live. */
export function Offers({ products }: { products: string[] }) {
  const fri = nextFriday(10);
  const offers: Offer[] = [
    { product: "flights", tag: "Weekend escape", title: "Paris for the weekend", photo: "/images/offers/paris.jpg", text: "Friday out, Sunday back. Cafés, galleries and the Seine.",
      cta: "See weekend fares", art: "M3 21h18M6 21V10l6-7 6 7v11M10 21v-5h4v5",
      href: `/flights?origin=LHR&destination=CDG&departure_date=${inDays(fri)}&return_date=${inDays(fri + 2)}&adults=1&children=0&cabin=economy` },
    { product: "flights", tag: "Winter sun", title: "Dubai sunshine", photo: "/images/offers/dubai.jpg", text: "Swap grey skies for 28 °C. A week in the sun from London.",
      cta: "Find sunny fares", art: "M12 3v2m0 14v2m9-9h-2M5 12H3m15.4-6.4-1.4 1.4M7 17l-1.4 1.4m0-12.8L7 7m10 10 1.4 1.4M12 8a4 4 0 100 8 4 4 0 000-8z",
      href: `/flights?origin=LHR&destination=DXB&departure_date=${inDays(30)}&return_date=${inDays(37)}&adults=2&children=0&cabin=economy` },
    { product: "flights", tag: "Book early", title: "New York in spring", photo: "/images/offers/new-york.jpg", text: "Plan ahead for the best choice of flights and times.",
      cta: "Plan your trip", art: "M4 21V8l4-3 4 3v13M12 21V4l4-2 4 2v17M2 21h20",
      href: `/flights?origin=LHR&destination=JFK&departure_date=${inDays(75)}&return_date=${inDays(82)}&adults=1&children=0&cabin=economy` },
    { product: "hotels", tag: "City stay", title: "Three nights in Lisbon", photo: "/images/offers/lisbon.jpg", text: "Hand-picked hotels in the old town and by the river.",
      cta: "Browse hotels", art: "M3 21V7l9-4 9 4v14M9 21v-6h6v6M7 10h2m6 0h2",
      href: `/search/hotel?location=LIS&start_date=${inDays(21)}&end_date=${inDays(24)}&adults=2&children=0&rooms=1` },
    { product: "cars", tag: "Road trip", title: "Drive the Algarve", photo: "/images/offers/algarve.jpg", text: "Pick up at Faro airport and follow the coast for a week.",
      cta: "Compare cars", art: "M5 17h14M6 17l1.5-6h9L18 17M7.5 17a1.5 1.5 0 11-3 0m15 0a1.5 1.5 0 11-3 0M8 11l1-3h6l1 3",
      href: `/search/car?location=FAO&start_date=${inDays(28)}&end_date=${inDays(35)}&start_time=10:00&end_time=10:00&driver_age=30` },
    { product: "cruises", tag: "At sea", title: "Mediterranean cruise", photo: "/images/offers/cruise.jpg", text: "Sail from Barcelona to Italy and France. Cabins for every budget.",
      cta: "View cruises", art: "M3 17c2 2 4 2 6 0s4-2 6 0 4 2 6 0M5 14l1-5h12l1 5M9 9V5h6v4",
      href: `/search/cruise?location=BCN&start_date=${inDays(60)}&end_date=${inDays(67)}&adults=2&children=0` },
  ];
  const shown = offers.filter((o) => products.includes(o.product)).slice(0, 6);
  if (shown.length === 0) return null;
  return (
    <section className="flex flex-col gap-5">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <span className="text-xs font-semibold uppercase tracking-widest text-brand">Offers</span>
          <h2 className="text-2xl font-semibold text-slate-900 sm:text-3xl">Trips we love right now</h2>
          <p className="text-sm text-slate-500">Dates are filled in for you; prices are live and include taxes and fees.</p>
        </div>
      </div>
      <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
        {shown.map((o, i) => (
          <Link key={o.title} href={o.href}
                className="group flex flex-col overflow-hidden rounded-2xl border bg-white shadow-sm transition hover:-translate-y-1 hover:shadow-xl">
            <div className="relative h-44 overflow-hidden bg-brand-soft">
              <Image src={o.photo} alt={o.title} fill sizes="(min-width: 1024px) 380px, (min-width: 640px) 50vw, 100vw"
                     priority={i < 3} className="object-cover transition duration-500 group-hover:scale-105" />
              <div className="absolute inset-0 bg-gradient-to-t from-black/45 via-black/5 to-transparent" />
              <svg viewBox="0 0 24 24" className="absolute bottom-3 right-3 h-7 w-7 text-white/90 drop-shadow"
                   fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                <path d={o.art} />
              </svg>
              <span className="absolute left-4 top-4 rounded-full bg-white/90 px-3 py-1 text-xs font-semibold text-slate-900 shadow-sm">{o.tag}</span>
            </div>
            <div className="flex flex-1 flex-col gap-1.5 p-5">
              <span className="text-lg font-semibold text-slate-900">{o.title}</span>
              <span className="flex-1 text-sm text-slate-500">{o.text}</span>
              <span className="mt-2 text-sm font-semibold text-brand group-hover:underline">{o.cta} →</span>
            </div>
          </Link>
        ))}
      </div>
    </section>
  );
}
