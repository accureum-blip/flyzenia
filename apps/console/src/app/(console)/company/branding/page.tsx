import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { removeBrandLogo, saveBranding, uploadBrandLogo } from "../actions";

export default function BrandingPage() {
  return (
    <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
      <Branding />
    </Suspense>
  );
}

const SOURCE: Record<string, string> = {
  own: "your own brand",
  upstream: "the brand of the partner you sell through",
  platform: "the platform's brand",
};

async function Branding() {
  const api = await serverApi();
  const { data: b } = await api.GET("/v1/partner/branding");
  if (!b) return <p className="text-sm text-slate-600">This account does not belong to a partner.</p>;
  const editable = b.allowed && b.can_manage;
  return (
    <div className="flex flex-col gap-6 text-sm">
      <h1 className="text-2xl font-semibold">Branding</h1>
      <p className="max-w-3xl text-slate-600">
        Your brand goes on your customers&apos; e-tickets, vouchers and receipts, and on the emails they get about their
        bookings (sent in your name, with replies to your support email).
      </p>

      <section className="flex max-w-3xl items-center gap-4 rounded-lg border p-4">
        <div className="flex h-14 min-w-40 items-center gap-2 rounded-md px-3 text-white" style={{ background: b.shown.primary_color }}>
          {/* eslint-disable-next-line @next/next/no-img-element -- logo from the storage host */}
          {b.shown.logo_url ? <img src={b.shown.logo_url} alt="" className="h-8 rounded bg-white p-0.5" /> : null}
          <span className="font-semibold">{b.shown.name}</span>
        </div>
        <div>
          <div>Your customers now see <strong>{SOURCE[b.shown.source] ?? b.shown.source}</strong>.</div>
          <div className={b.allowed ? "text-slate-500" : "text-amber-700"}>{b.allowed_reason}.</div>
        </div>
      </section>

      {editable ? (
        <div className="grid max-w-4xl gap-6 md:grid-cols-[1fr_16rem]">
          <ActionForm action={saveBranding} className="flex flex-col gap-3">
            <Field label="Name shown to customers">
              <input name="display_name" required minLength={2} maxLength={120} defaultValue={b.display_name ?? ""} className={inputClass} />
            </Field>
            <Field label="Brand colour">
              <input name="primary_color" type="color" defaultValue={b.primary_color ?? "#0f172a"} className="h-9 w-20 rounded border" />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Support email"><input name="support_email" type="email" defaultValue={b.support_email ?? ""} className={inputClass} /></Field>
              <Field label="Support phone"><input name="support_phone" maxLength={40} defaultValue={b.support_phone ?? ""} className={inputClass} /></Field>
            </div>
            <Field label="Footer (company name, address, registration)">
              <input name="footer_text" maxLength={300} defaultValue={b.footer_text ?? ""} className={inputClass} />
            </Field>
            <div><Submit>Save brand</Submit></div>
          </ActionForm>
          <aside className="flex flex-col gap-3">
            {/* eslint-disable-next-line @next/next/no-img-element -- logo from the storage host */}
            {b.logo_url ? <img src={b.logo_url} alt="Your logo" className="max-h-20 self-start rounded border p-1" /> : <p className="text-slate-500">No logo yet.</p>}
            {b.display_name ? (
              <ActionForm action={uploadBrandLogo} className="flex flex-col gap-2">
                <Field label="Logo (PNG, JPEG or WebP, up to 1 MB)">
                  <input name="file" type="file" accept="image/png,image/jpeg,image/webp" className="text-sm" />
                </Field>
                <div><Submit tone="plain">Upload logo</Submit></div>
              </ActionForm>
            ) : <p className="text-slate-500">Save your brand name first, then add a logo.</p>}
            {b.logo_url && <ActionForm action={removeBrandLogo}><Submit tone="plain">Remove logo</Submit></ActionForm>}
          </aside>
        </div>
      ) : b.allowed ? (
        <p className="text-slate-500">Only your company&apos;s owner or administrators can change the brand.</p>
      ) : null}
    </div>
  );
}
