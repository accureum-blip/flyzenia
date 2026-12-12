import Link from "next/link";
import { currentTenant } from "@/lib/tenant";

export async function SiteFooter() {
  const tenant = await currentTenant();
  if (!tenant) return null;
  const b = tenant.branding;
  return (
    <footer className="mt-16 bg-slate-950 text-sm text-slate-400">
      <div className="h-1 bg-gradient-to-r from-brand via-brand-accent to-brand" />
      <div className="mx-auto grid max-w-6xl gap-10 px-6 py-12 md:grid-cols-[1.4fr_1fr_1fr_1fr]">
        <div className="flex flex-col gap-3">
          <span className="text-lg font-semibold tracking-tight text-white">{b.display_name}</span>
          {b.tagline && <span className="text-slate-300">{b.tagline}</span>}
          {b.footer_text && <span className="whitespace-pre-line leading-relaxed">{b.footer_text}</span>}
        </div>
        {(b.support_email || b.support_phone) && (
          <div className="flex flex-col gap-2">
            <span className="text-xs font-semibold uppercase tracking-widest text-slate-500">Support</span>
            {b.support_email && <a href={`mailto:${b.support_email}`} className="hover:text-white">{b.support_email}</a>}
            {b.support_phone && <span>{b.support_phone}</span>}
          </div>
        )}
        <div className="flex flex-col gap-2">
          <span className="text-xs font-semibold uppercase tracking-widest text-slate-500">Your trip</span>
          <Link href="/find-booking" className="hover:text-white">Find my booking</Link>
          <Link href="/trips" className="hover:text-white">My trips</Link>
        </div>
        <div className="flex flex-col gap-2">
          <span className="text-xs font-semibold uppercase tracking-widest text-slate-500">Legal</span>
          {b.terms_url && <a href={b.terms_url} className="hover:text-white" rel="noreferrer">Terms &amp; conditions</a>}
          {b.privacy_url && <a href={b.privacy_url} className="hover:text-white" rel="noreferrer">Privacy policy</a>}
          <span className="text-xs text-slate-500">Prices include taxes and fees.</span>
        </div>
      </div>
    </footer>
  );
}
