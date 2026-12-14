import Link from "next/link";
import { money, STATUS_LABEL } from "@/lib/format";
import { hasTicket, PRODUCT_LABEL, statusTone, type Trip, tripTitle } from "@/lib/trips";

const ICONS: Record<string, string> = {
  flight: "M21 15.5v-2l-8-5V3.5a1.5 1.5 0 00-3 0V8.5l-8 5v2l8-2.5V18l-2 1.5V21l3.5-1 3.5 1v-1.5L13 18v-5z",
  hotel: "M3 21V7l9-4 9 4v14M9 21v-6h6v6M7 10h2m6 0h2",
  car: "M5 17h14M6 17l1.5-6h9L18 17M7.5 17a1.5 1.5 0 11-3 0m15 0a1.5 1.5 0 11-3 0",
  cruise: "M3 17c2 2 4 2 6 0s4-2 6 0 4 2 6 0M5 14l1-5h12l1 5M9 9V5h6v4",
};

const date = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

/** One booking in a list: what, when, who, references, status, price and quick document links. */
export function TripCard({ t }: { t: Trip }) {
  const flight = t.product === "flight";
  return (
    <div className="card flex flex-col overflow-hidden transition hover:shadow-md sm:flex-row">
      <div className="flex items-center justify-center bg-[linear-gradient(135deg,var(--brand),var(--brand-deep))] p-5 text-white sm:w-28">
        <svg viewBox="0 0 24 24" className="h-9 w-9" fill={flight ? "currentColor" : "none"} stroke={flight ? "none" : "currentColor"}
             strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d={ICONS[t.product] ?? ICONS.flight} /></svg>
      </div>
      <div className="flex flex-1 flex-col gap-3 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <span className="text-xs font-semibold uppercase tracking-widest text-slate-400">{PRODUCT_LABEL[t.product] ?? t.product}</span>
            <Link href={`/trips/${t.id}`} className="block text-lg font-semibold text-slate-900 hover:text-brand">{tripTitle(t)}</Link>
            <span className="text-sm text-slate-500">
              {t.departure_at && date(t.departure_at)}
              {t.ends_at && t.ends_at !== t.departure_at && ` – ${date(t.ends_at)}`}
              {t.lead_passenger && ` · ${t.lead_passenger}`}{t.travellers > 1 && ` +${t.travellers - 1}`}
            </span>
          </div>
          <div className="text-right">
            <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${statusTone(t.status)}`}>{STATUS_LABEL[t.status] ?? t.status}</span>
            <div className="mt-1 text-lg font-semibold text-slate-900">{money(t.total_amount, t.currency)}</div>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2 border-t pt-3 text-sm">
          <span className="text-slate-500">Booking <strong className="font-mono text-slate-900">{t.reference}</strong></span>
          {t.supplier_reference && (
            <span className="text-slate-500">{flight ? "PNR" : "Confirmation"} <strong className="font-mono text-slate-900">{t.supplier_reference}</strong></span>
          )}
          {t.balance_due_at && <span className="text-amber-700">Balance due {date(t.balance_due_at)}</span>}
          <span className="ml-auto flex flex-wrap gap-4">
            {hasTicket(t) && <a href={`/trips/${t.id}/documents/itinerary`} className="font-medium text-brand hover:underline">{flight ? "E-ticket" : "Voucher"} ↓</a>}
            {t.paid && <a href={`/trips/${t.id}/documents/receipt`} className="font-medium text-brand hover:underline">Receipt ↓</a>}
            <Link href={`/trips/${t.id}`} className="font-medium text-slate-700 hover:text-brand">Manage →</Link>
          </span>
        </div>
      </div>
    </div>
  );
}
