import Link from "next/link";
import type { Tenant } from "@/lib/tenant";

const PRODUCT_TILES = [
  { key: "flights", label: "Flights", text: "Hundreds of airlines, one simple search.", icon: "M21 15.5v-2l-8-5V3.5a1.5 1.5 0 00-3 0V8.5l-8 5v2l8-2.5V18l-2 1.5V21l3.5-1 3.5 1v-1.5L13 18v-5z", fill: true },
  { key: "hotels", label: "Hotels", text: "Stays from city boutiques to beach resorts.", icon: "M3 21V7l9-4 9 4v14M9 21v-6h6v6M7 10h2m6 0h2" },
  { key: "cars", label: "Car rental", text: "Pick up at the airport and go.", icon: "M5 17h14M6 17l1.5-6h9L18 17M7.5 17a1.5 1.5 0 11-3 0m15 0a1.5 1.5 0 11-3 0" },
  { key: "cruises", label: "Cruises", text: "Ocean and river cruises, pay a deposit now.", icon: "M3 17c2 2 4 2 6 0s4-2 6 0 4 2 6 0M5 14l1-5h12l1 5M9 9V5h6v4" },
];

/** Shown when the brand sells more than flights. */
export function ProductTiles({ products }: { products: string[] }) {
  const tiles = PRODUCT_TILES.filter((t) => products.includes(t.key));
  if (tiles.length < 2) return null;
  return (
    <section className="flex flex-col gap-4">
      <h2 className="text-2xl font-semibold text-slate-900">Everything for your trip</h2>
      <div className={`grid gap-4 sm:grid-cols-2 ${tiles.length > 3 ? "lg:grid-cols-4" : "lg:grid-cols-3"}`}>
        {tiles.map((t) => (
          <a key={t.key} href="#search" className="group flex flex-col gap-3 rounded-2xl border bg-white p-5 transition hover:border-brand/40 hover:shadow-md">
            <span className="grid h-12 w-12 place-items-center rounded-xl bg-brand-soft text-brand transition group-hover:bg-brand group-hover:text-white">
              <svg viewBox="0 0 24 24" className="h-6 w-6" fill={t.fill ? "currentColor" : "none"} stroke={t.fill ? "none" : "currentColor"}
                   strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d={t.icon} /></svg>
            </span>
            <span className="font-semibold text-slate-900">{t.label}</span>
            <span className="text-sm text-slate-500">{t.text}</span>
          </a>
        ))}
      </div>
    </section>
  );
}

const STEPS = [
  { n: 1, title: "Search and compare", text: "See live prices with taxes and fees included, and filter by what matters to you." },
  { n: 2, title: "Book securely", text: "Pay by card on a protected checkout. Your booking is confirmed in minutes." },
  { n: 3, title: "Travel with everything in one place", text: "E-tickets, receipts and changes are in My trips, on any device." },
];

export function HowItWorks() {
  return (
    <section className="grid gap-6 rounded-3xl bg-white p-6 sm:p-10 lg:grid-cols-[1fr_2fr]">
      <div className="flex flex-col gap-2">
        <span className="text-xs font-semibold uppercase tracking-widest text-brand">How it works</span>
        <h2 className="text-2xl font-semibold text-slate-900 sm:text-3xl">Booking made simple</h2>
        <p className="text-sm text-slate-500">No hidden extras at the end. The price you see is the price you pay.</p>
      </div>
      <ol className="grid gap-5 sm:grid-cols-3">
        {STEPS.map((s) => (
          <li key={s.n} className="flex flex-col gap-2">
            <span className="grid h-10 w-10 place-items-center rounded-full bg-brand text-sm font-semibold text-white">{s.n}</span>
            <span className="font-semibold text-slate-900">{s.title}</span>
            <span className="text-sm text-slate-500">{s.text}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

/** "Need help?" band with the brand's own contact details. */
export function HelpStrip({ tenant }: { tenant: Tenant }) {
  const b = tenant.branding;
  return (
    <section className="flex flex-col items-start justify-between gap-5 rounded-3xl bg-[linear-gradient(135deg,var(--brand),var(--brand-deep))] p-6 text-white sm:flex-row sm:items-center sm:p-10">
      <div>
        <h2 className="text-2xl font-semibold">Need a hand with your trip?</h2>
        <p className="mt-1 text-white/80">
          Our travel team is here to help with bookings, changes and questions.
          {b.support_phone && <> Call <a href={`tel:${b.support_phone.replace(/[^+0-9]/g, "")}`} className="font-semibold underline">{b.support_phone}</a>.</>}
        </p>
      </div>
      <div className="flex flex-wrap gap-3">
        <Link href="/contact" className="rounded-full bg-white px-5 py-2.5 text-sm font-semibold text-slate-900 hover:bg-white/90">Contact us</Link>
        <Link href="/help" className="rounded-full border border-white/50 px-5 py-2.5 text-sm font-semibold text-white hover:bg-white/10">Help centre</Link>
      </div>
    </section>
  );
}
