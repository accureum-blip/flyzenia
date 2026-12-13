import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { PRODUCTS } from "@/lib/products";
import { refreshFxRates, savePlatformSettings, setFxRate } from "./actions";

export default function SettingsPage() {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Platform settings</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          The main storefront&apos;s identity and currencies, the exchange rates pricing uses, and how this
          deployment is configured. White-label brands have their own settings under White-label brands.
        </p>
      </div>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}><Settings /></Suspense>
    </div>
  );
}

const card = "rounded-xl border bg-white p-5 shadow-xs";

async function Settings() {
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/admin/settings");
  if (!data) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "You do not have access to platform settings."}</p>;
  const { platform: p, fx_rates: fx, system } = data;
  const warnings = system.items.filter((i) => i.warning);

  return (
    <div className="flex flex-col gap-6 text-sm">
      {warnings.length > 0 && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-900">
          <p className="font-medium">{warnings.length} configuration item{warnings.length === 1 ? " needs" : "s need"} attention ({system.environment})</p>
          <ul className="mt-1 list-disc pl-5">
            {warnings.map((w) => <li key={w.key}>{w.label}: {w.warning}</li>)}
          </ul>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <section className={card}>
          <h2 className="font-semibold">Main storefront</h2>
          <p className="mb-3 text-xs text-slate-500">
            {p.domains.map((d) => d.domain).join(", ") || "No domain"}
            {p.updated_at && <> · last changed {when(p.updated_at)}{p.updated_by_name && ` by ${p.updated_by_name}`}</>}
          </p>
          <ActionForm action={savePlatformSettings} className="flex flex-col gap-3">
            <div className="grid grid-cols-2 gap-3">
              <Field label="Platform name"><input name="name" required minLength={2} maxLength={80} defaultValue={p.name} className={inputClass} /></Field>
              <Field label="Default language"><input name="default_locale" required pattern="[a-z]{2}(-[A-Z]{2})?" defaultValue={p.default_locale} className={`${inputClass} w-28`} /></Field>
              <Field label="Default currency"><input name="default_currency" required pattern="[A-Za-z]{3}" defaultValue={p.default_currency} className={`${inputClass} w-24 uppercase`} /></Field>
              <Field label="Currencies shoppers can choose"><input name="currencies" defaultValue={p.currencies.join(", ")} className={`${inputClass} uppercase`} /></Field>
            </div>
            <div className="flex flex-wrap gap-4">
              {PRODUCTS.map((x) => (
                <label key={x.code} className={`flex items-center gap-1.5 ${x.bookable ? "" : "text-slate-400"}`} title={x.bookable ? undefined : `${x.label} are not bookable yet`}>
                  <input type="checkbox" name="products" value={x.code} defaultChecked={p.products.includes(x.code)} /> Sell {x.label.toLowerCase()}{!x.bookable && " (coming)"}
                </label>
              ))}
              <label className="flex items-center gap-1.5"><input type="checkbox" name="customer_signup" defaultChecked={p.customer_signup} /> Shoppers can create accounts</label>
            </div>
            <p className="text-xs text-slate-500">Every selling currency needs exchange rates from the default currency and from the currencies of your pricing rules.</p>
            <div><Submit>Save settings</Submit></div>
          </ActionForm>
        </section>

        <section className={card}>
          <h2 className="mb-3 font-semibold">Deployment configuration <span className="ml-1 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">{system.environment}</span></h2>
          <dl className="grid grid-cols-[14rem_1fr] gap-y-1.5">
            {system.items.map((i) => (
              <div key={i.key} className="contents">
                <dt className="text-slate-500">{i.label}</dt>
                <dd className={i.warning ? "text-amber-700" : ""}>{i.value}{i.warning && <span className="block text-xs">{i.warning}</span>}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-3 text-xs text-slate-500">Set through environment variables on the API server (see docs/DEPLOYMENT_AWS.md and DEPLOYMENT_LOCAL.md); secret values are never shown.</p>
        </section>
      </div>

      <section className={card}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <h2 className="font-semibold">Exchange rates</h2>
          <ActionForm action={refreshFxRates} className="flex flex-col items-end gap-1 text-right text-xs">
            <Submit tone="plain">Refresh from ECB now</Submit>
          </ActionForm>
        </div>
        <p className="mb-3 text-xs text-slate-500">
          Used to convert supplier fares and pricing-rule amounts into the shopper&apos;s currency. A new rate applies to new searches; bookings keep the rate they were priced with.
          Rates follow the European Central Bank&apos;s daily reference rates (refreshed every working day after 16:00 CET; large jumps are held back for a person to check).
          A rate you set by hand stays in force until the next refresh changes that pair.
        </p>
        <table className="w-full">
          <thead>
            <tr className="text-left text-xs text-slate-500">
              <th className="pr-4">Pair</th><th className="pr-4 text-right">Rate</th><th className="pr-4 text-right">Previous</th>
              <th className="pr-4">Source</th><th className="pr-4">Since</th><th>Sells in quote currency</th>
            </tr>
          </thead>
          <tbody>
            {fx.map((r) => (
              <tr key={`${r.base}${r.quote}`} className="border-t">
                <td className="py-1.5 pr-4 font-medium">1 {r.base} → {r.quote}</td>
                <td className="pr-4 text-right font-mono">{Number(r.rate).toFixed(4)}</td>
                <td className="pr-4 text-right font-mono text-slate-400">{r.previous_rate ? Number(r.previous_rate).toFixed(4) : "—"}</td>
                <td className="pr-4 text-xs">{r.source}</td>
                <td className="pr-4 text-slate-500">{when(r.valid_from)}</td>
                <td className="text-xs">{r.used_by_storefront ? "Yes" : <span className="text-slate-400">No</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <ActionForm action={setFxRate} className="mt-4 flex flex-wrap items-end gap-3 border-t pt-4">
          <Field label="From"><input name="base" required pattern="[A-Za-z]{3}" placeholder="EUR" className={`${inputClass} w-20 uppercase`} /></Field>
          <Field label="To"><input name="quote" required pattern="[A-Za-z]{3}" placeholder="USD" className={`${inputClass} w-20 uppercase`} /></Field>
          <Field label="Rate (1 From = ? To)"><input name="rate" required inputMode="decimal" pattern="[0-9]+(\.[0-9]{1,10})?" className={`${inputClass} w-36`} /></Field>
          <label className="flex items-center gap-1.5 pb-2"><input type="checkbox" name="set_inverse" defaultChecked /> Also set the reverse rate</label>
          <Submit>Set rate</Submit>
        </ActionForm>
      </section>
    </div>
  );
}
