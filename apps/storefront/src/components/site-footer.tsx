import Link from "next/link";
import { currentTenant } from "@/lib/tenant";

const PRODUCT_LINKS: [string, string][] = [["flights", "Flights"], ["hotels", "Hotels"], ["cars", "Car rental"], ["cruises", "Cruises"]];

export async function SiteFooter() {
  const tenant = await currentTenant();
  if (!tenant) return null;
  const b = tenant.branding;
  const year = new Date().getUTCFullYear();
  const col = "flex flex-col gap-2.5";
  const head = "mb-1 text-xs font-semibold uppercase tracking-widest text-slate-500";
  return (
    <footer className="mt-16 bg-slate-950 text-sm text-slate-400 print:hidden">
      <div className="h-1 bg-gradient-to-r from-brand via-brand-accent to-brand" />
      <div className="mx-auto grid max-w-6xl gap-10 px-6 py-14 sm:grid-cols-2 lg:grid-cols-[1.5fr_1fr_1fr_1fr_1fr]">
        <div className="flex flex-col gap-3">
          <span className="text-lg font-semibold tracking-tight text-white">{b.display_name}</span>
          {b.tagline && <span className="text-slate-300">{b.tagline}</span>}
          {b.support_email && <a href={`mailto:${b.support_email}`} className="hover:text-white">✉ {b.support_email}</a>}
          {b.support_phone && <a href={`tel:${b.support_phone.replace(/[^+0-9]/g, "")}`} className="hover:text-white">☏ {b.support_phone}</a>}
        </div>
        <div className={col}>
          <span className={head}>Book</span>
          {PRODUCT_LINKS.filter(([k]) => tenant.products.includes(k)).map(([k, label]) => (
            <Link key={k} href="/#search" className="hover:text-white">{label}</Link>
          ))}
        </div>
        <div className={col}>
          <span className={head}>Your trip</span>
          <Link href="/trips" className="hover:text-white">My trips</Link>
          <Link href="/find-booking" className="hover:text-white">Find my booking</Link>
          <Link href="/account/documents" className="hover:text-white">Tickets &amp; receipts</Link>
          <Link href="/account" className="hover:text-white">My account</Link>
        </div>
        <div className={col}>
          <span className={head}>Help</span>
          <Link href="/help" className="hover:text-white">Help centre</Link>
          <Link href="/contact" className="hover:text-white">Contact us</Link>
          <Link href="/help#changes" className="hover:text-white">Changes &amp; cancellations</Link>
        </div>
        <div className={col}>
          <span className={head}>Legal</span>
          <Link href="/terms" className="hover:text-white">Terms &amp; conditions</Link>
          <Link href="/privacy" className="hover:text-white">Privacy policy</Link>
          <Link href="/privacy#cookies" className="hover:text-white">Cookies</Link>
        </div>
      </div>
      <div className="border-t border-white/10">
        <div className="mx-auto flex max-w-6xl flex-col gap-3 px-6 py-6 text-xs sm:flex-row sm:items-center sm:justify-between">
          <span>© {year} {b.display_name}. {b.footer_text ? <span className="whitespace-pre-line">{b.footer_text}</span> : "All rights reserved."}</span>
          <span className="flex flex-wrap items-center gap-2">
            <span>Prices include taxes and fees · Secure payments</span>
            {["VISA", "Mastercard", "AMEX"].map((c) => (
              <span key={c} className="rounded border border-white/20 px-1.5 py-0.5 font-semibold tracking-wide text-slate-300">{c}</span>
            ))}
          </span>
        </div>
      </div>
    </footer>
  );
}
