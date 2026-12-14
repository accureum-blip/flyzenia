import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { InfoPage } from "@/components/info-page";
import { currentTenant } from "@/lib/tenant";
import { ContactForm } from "./contact-form";

export default function ContactPage() {
  return <Suspense fallback={<p className="text-slate-500">Loading…</p>}><Contact /></Suspense>;
}

async function Contact() {
  const t = await currentTenant();
  if (!t) return null;
  const b = t.branding;
  const api = await serverApi({ storefront: true });
  const { data: me } = await api.GET("/v1/me");
  const known = me && !me.is_guest ? me : null;
  return (
    <InfoPage eyebrow="Contact" title="We're here to help"
              intro={<>Questions about a booking, a change or a refund? Send us a message or reach {b.display_name} directly.</>}>
      <div className="grid gap-6 lg:grid-cols-[1fr_18rem]">
        <ContactForm name={known?.full_name ?? undefined} email={known?.email ?? undefined} />
        <aside className="flex flex-col gap-4">
          {b.support_email && (
            <div className="rounded-2xl border bg-white p-5">
              <span className="text-xs font-semibold uppercase tracking-widest text-slate-500">Email</span>
              <a href={`mailto:${b.support_email}`} className="mt-1 block font-semibold text-brand">{b.support_email}</a>
              <span className="text-sm text-slate-500">We reply within 24 hours.</span>
            </div>
          )}
          {b.support_phone && (
            <div className="rounded-2xl border bg-white p-5">
              <span className="text-xs font-semibold uppercase tracking-widest text-slate-500">Phone</span>
              <a href={`tel:${b.support_phone.replace(/[^+0-9]/g, "")}`} className="mt-1 block font-semibold text-brand">{b.support_phone}</a>
            </div>
          )}
          <div className="rounded-2xl border bg-white p-5 text-sm">
            <span className="text-xs font-semibold uppercase tracking-widest text-slate-500">Quick answers</span>
            <ul className="mt-2 flex flex-col gap-1.5">
              <li><Link href="/trips" className="text-brand hover:underline">Download my e-ticket or receipt</Link></li>
              <li><Link href="/find-booking" className="text-brand hover:underline">Find a guest booking</Link></li>
              <li><Link href="/help#changes" className="text-brand hover:underline">Changes and cancellations</Link></li>
            </ul>
          </div>
          {b.footer_text && <p className="whitespace-pre-line text-xs text-slate-500">{b.footer_text}</p>}
        </aside>
      </div>
    </InfoPage>
  );
}
