import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { money } from "@/lib/format";
import { PRODUCTS } from "@/lib/products";
import { FONTS } from "@/lib/themes";
import { Loading, type Query } from "../desk/ui";
import { removeLogo, saveBranding, saveSettings, uploadLogo } from "./actions";
import { BrandHeader, brandContext, Hidden, Refused } from "./ui";

export default function BrandPage({ searchParams }: PageProps<"/brand">) {
  return <Suspense fallback={<Loading />}><Brand searchParams={searchParams} /></Suspense>;
}

async function Brand({ searchParams }: { searchParams: Promise<Query> }) {
  const { tenantId, suffix } = await brandContext(await searchParams);
  const api = await serverApi();
  const { data: b, error } = await api.GET("/v1/tenants/{tenant_id}", { params: { path: { tenant_id: tenantId } } });
  if (!b) return <Refused error={error} />;
  const t = b.branding;
  const font = b.theme ? FONTS[b.theme.style.font].css : "inherit";
  return (
    <div className="flex flex-col gap-8">
      <BrandHeader brand={b} suffix={suffix} active="/brand" />
      {b.go_live_blockers.length > 0 && (
        <p className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm">Before going live: {b.go_live_blockers.join("; ")}.</p>
      )}
      {b.status === "suspended" && <p className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm">The storefront is offline: {b.status_reason}</p>}
      {b.subscription && (
        <p className="text-sm text-slate-600">
          Plan <strong>{b.subscription.plan_name}</strong>: {money(b.subscription.monthly_fee, b.subscription.currency)} a month,
          {" "}{b.subscription.included_bookings} bookings included, then {money(b.subscription.booking_fee, b.subscription.currency)} each
          {Number(b.subscription.sales_percent) > 0 && <> plus {Number(b.subscription.sales_percent)} % of sales</>}.
          {b.subscription.in_trial && <> Free trial until {b.subscription.trial_ends_on}.</>}
        </p>
      )}

      <section className="grid gap-6 lg:grid-cols-[1fr_22rem]">
        <ActionForm action={saveBranding} className="grid max-w-2xl grid-cols-2 gap-3">
          <Hidden tenantId={b.id} />
          <h2 className="col-span-2 font-semibold">Brand &amp; content</h2>
          <Field label="Brand name"><input name="display_name" required minLength={2} maxLength={80} defaultValue={t.display_name} className={inputClass} /></Field>
          <Field label="Tagline"><input name="tagline" maxLength={160} defaultValue={t.tagline ?? ""} className={inputClass} /></Field>
          <Field label="Main colour"><input name="primary_color" type="color" defaultValue={t.primary_color} className="h-9 w-20 rounded-lg border" /></Field>
          <Field label="Accent colour"><input name="accent_color" type="color" defaultValue={t.accent_color} className="h-9 w-20 rounded-lg border" /></Field>
          <input type="hidden" name="font" value={t.font} />
          <p className="col-span-2 text-xs text-slate-500">
            Layout, fonts and corners come from your website theme
            {b.theme && <> (now <Link href={`/brand/themes${suffix}`} className="text-indigo-600 hover:underline">{b.theme.name}</Link>)</>}.
          </p>
          <Field label="Home page heading"><input name="hero_heading" maxLength={120} defaultValue={t.hero_heading ?? ""} className={inputClass} /></Field>
          <Field label="Home page text"><input name="hero_text" maxLength={400} defaultValue={t.hero_text ?? ""} className={inputClass} /></Field>
          <Field label="Support email"><input name="support_email" type="email" defaultValue={t.support_email ?? ""} className={inputClass} /></Field>
          <Field label="Support phone"><input name="support_phone" maxLength={40} defaultValue={t.support_phone ?? ""} className={inputClass} /></Field>
          <Field label="Terms URL"><input name="terms_url" type="url" defaultValue={t.terms_url ?? ""} className={inputClass} /></Field>
          <Field label="Privacy URL"><input name="privacy_url" type="url" defaultValue={t.privacy_url ?? ""} className={inputClass} /></Field>
          <label className="col-span-2 flex flex-col gap-1 text-sm"><span className="text-slate-600">Footer</span>
            <textarea name="footer_text" maxLength={400} rows={2} defaultValue={t.footer_text ?? ""} className={inputClass} /></label>
          <div className="col-span-2"><Submit>Save</Submit></div>
        </ActionForm>

        <aside className="flex flex-col gap-3">
          <h2 className="font-semibold">Preview</h2>
          <div className="overflow-hidden rounded-lg border text-sm" style={{ fontFamily: font }}>
            <div className="flex items-center gap-2 px-3 py-2 text-white" style={{ background: t.primary_color }}>
              {/* eslint-disable-next-line @next/next/no-img-element -- logo from the storage host */}
              {t.logo_url ? <img src={t.logo_url} alt="" className="h-6" /> : null}
              <span className="font-semibold">{t.display_name}</span>
            </div>
            <div className="flex flex-col gap-2 p-3">
              <strong>{t.hero_heading ?? "Find your next flight"}</strong>
              <span className="text-slate-600">{t.hero_text ?? t.tagline}</span>
              <span className="self-start rounded-lg px-2 py-1 text-white" style={{ background: t.accent_color }}>Search flights</span>
            </div>
            {t.footer_text && <div className="border-t px-3 py-2 text-xs text-slate-500">{t.footer_text}</div>}
          </div>
          <ActionForm action={uploadLogo} className="flex flex-col gap-2">
            <Hidden tenantId={b.id} />
            <Field label="Logo (PNG, JPEG or WebP, up to 1 MB)"><input name="file" type="file" accept="image/png,image/jpeg,image/webp" className="text-sm" /></Field>
            <div><Submit tone="plain">Upload logo</Submit></div>
          </ActionForm>
          {t.logo_url && (
            <ActionForm action={removeLogo}><Hidden tenantId={b.id} /><Submit tone="plain">Remove logo</Submit></ActionForm>
          )}
        </aside>
      </section>

      <section>
        <ActionForm action={saveSettings} className="flex max-w-2xl flex-col gap-3">
          <Hidden tenantId={b.id} />
          <h2 className="font-semibold">Selling</h2>
          <div className="flex flex-wrap gap-3">
            <Field label="Default currency"><input name="default_currency" required pattern="[A-Za-z]{3}" defaultValue={b.settings.default_currency} className={`${inputClass} w-24 uppercase`} /></Field>
            <Field label="Currencies shoppers can choose"><input name="currencies" defaultValue={b.settings.currencies.join(", ")} className={`${inputClass} w-64 uppercase`} /></Field>
          </div>
          <fieldset className="flex gap-4 text-sm">
            <legend className="mb-1 text-slate-600">Products</legend>
            {PRODUCTS.filter((x) => b.settings.allowed_products.includes(x.code)).map((x) => (
              <label key={x.code} className={`flex items-center gap-1 ${x.bookable ? "" : "text-slate-400"}`} title={x.bookable ? undefined : `${x.label} are not bookable yet`}>
                <input type="checkbox" name="products" value={x.code} defaultChecked={b.settings.products.includes(x.code)} /> {x.label}{!x.bookable && " (coming)"}
              </label>
            ))}
          </fieldset>
          {b.settings.allowed_products.length < PRODUCTS.length && (
            <p className="text-xs text-slate-500">To sell {PRODUCTS.filter((x) => !b.settings.allowed_products.includes(x.code)).map((x) => x.label.toLowerCase()).join(", ")}, ask the platform to add them to your plan.</p>
          )}
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" name="customer_signup" defaultChecked={b.settings.customer_signup} /> Shoppers can create accounts</label>
          <p className="text-xs text-slate-500">Each currency needs exchange rates from your default currency and from the currency of your pricing rules.</p>
          <div><Submit>Save settings</Submit></div>
        </ActionForm>
      </section>
    </div>
  );
}
