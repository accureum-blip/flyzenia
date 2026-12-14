import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { money, when } from "@/lib/format";
import { PLURAL, RULE_PRODUCTS } from "@/lib/products";
import { permissionCodes, requireMe } from "@/lib/session";
import { Loading, type Query } from "../../desk/ui";
import { addRule, endRule } from "../actions";
import { BrandHeader, brandContext, Hidden, Refused } from "../ui";

const COND_LABEL: Record<string, string> = { origin: "from", destination: "to", carrier: "airline", cabin: "cabin" };

export default function PricingPage({ searchParams }: PageProps<"/brand/pricing">) {
  return <Suspense fallback={<Loading />}><Pricing searchParams={searchParams} /></Suspense>;
}

async function Pricing({ searchParams }: { searchParams: Promise<Query> }) {
  const { tenantId, suffix } = await brandContext(await searchParams);
  const api = await serverApi();
  const [me, { data: b, error }, { data: rules }] = await Promise.all([
    requireMe(),
    api.GET("/v1/tenants/{tenant_id}", { params: { path: { tenant_id: tenantId } } }),
    api.GET("/v1/tenants/{tenant_id}/pricing-rules", { params: { path: { tenant_id: tenantId } } }),
  ]);
  if (!b) return <Refused error={error} />;
  const canManage = permissionCodes(me).includes("pricing.manage");
  return (
    <div className="flex flex-col gap-6 text-sm">
      <BrandHeader brand={b} suffix={suffix} active="/brand/pricing" />
      <div className="max-w-3xl rounded-lg border border-indigo-100 bg-indigo-50/60 p-3 text-slate-700">
        <strong>Your markup is your earning.</strong> It is added to every price your customers see on your website and
        that your staff quote at the <Link href={`/brand/desk${suffix}`} className="text-indigo-600 underline">Agent desk</Link>.
        On each paid booking it is credited to you: see{" "}
        <Link href={`/brand/earnings${suffix}`} className="text-indigo-600 underline">Earnings &amp; payouts</Link> and{" "}
        <Link href={`/brand/reports${suffix}`} className="text-indigo-600 underline">Sales reports</Link>.
        Example: a hotel at {b.settings.default_currency} 200.00 with a 10% markup and a 5.00 service fee costs your
        customer 225.00, and you earn 25.00.
      </div>
      <p className="max-w-3xl text-slate-600">
        Your markup and service fee are added to the supplier price on your storefront, with separate rules for each
        product you sell (per passenger means per guest for hotels, cars and cruises). Where several rules match, the lowest
        priority number wins; rules limited to a route, airline or cabin beat general ones only if their priority is lower.
        For hotels, cars and cruises, From is the city, pick-up place or port (To: the drop-off place); airline and cabin are for flights.
        Changes apply to new searches; booked trips keep their price. Amounts are in {b.settings.default_currency}.
      </p>
      {canManage && b.kind === "white_label" && (
        <ActionForm action={addRule} className="flex flex-wrap items-end gap-3">
          <Hidden tenantId={b.id} />
          <Field label="Product">
            <select name="product" className={inputClass}>
              {RULE_PRODUCTS.filter(([code]) => b.settings.allowed_products.includes(PLURAL[code])).map(([code, label]) => (
                <option key={code} value={code}>{label}</option>
              ))}
            </select>
          </Field>
          <Field label="Type">
            <select name="kind" className={inputClass}><option value="markup">Markup</option><option value="service_fee">Service fee</option></select>
          </Field>
          <Field label="Name"><input name="name" required minLength={2} maxLength={120} className={`${inputClass} w-48`} /></Field>
          <Field label="Percent"><input name="percent" type="number" min="0" max="100" step="0.01" defaultValue="0" className={`${inputClass} w-24`} /></Field>
          <Field label={`Fixed (${b.settings.default_currency})`}><input name="fixed_amount" type="number" min="0" step="0.01" defaultValue="0" className={`${inputClass} w-24`} /></Field>
          <label className="flex items-center gap-1 pb-2"><input type="checkbox" name="per_passenger" /> per passenger</label>
          <Field label="From (IATA)"><input name="origin" maxLength={3} className={`${inputClass} w-20 uppercase`} /></Field>
          <Field label="To (IATA)"><input name="destination" maxLength={3} className={`${inputClass} w-20 uppercase`} /></Field>
          <Field label="Airline (flights)"><input name="carrier" maxLength={2} minLength={2} placeholder="BA" className={`${inputClass} w-20 uppercase`} /></Field>
          <Field label="Cabin (flights)">
            <select name="cabin" defaultValue="" className={inputClass}>
              <option value="">Any</option><option value="economy">Economy</option>
              <option value="premium_economy">Premium economy</option><option value="business">Business</option>
              <option value="first">First</option>
            </select>
          </Field>
          <Field label="Priority"><input name="priority" type="number" min="1" max="1000" defaultValue="10" className={`${inputClass} w-20`} /></Field>
          <Submit>Add rule</Submit>
        </ActionForm>
      )}
      {(rules ?? []).length === 0 ? <p className="text-slate-500">No brand rules: the platform&apos;s default pricing applies.</p> : (
        <table>
          <thead>
            <tr className="text-left text-slate-500">
              <th className="pr-4">Rule</th><th className="pr-4">Product</th><th className="pr-4">Type</th><th className="pr-4">Amount</th><th className="pr-4">Applies to</th>
              <th className="pr-4">Priority</th><th className="pr-4">From</th><th className="pr-4">Status</th><th></th>
            </tr>
          </thead>
          <tbody>
            {(rules ?? []).map((r) => (
              <tr key={r.id} className={`border-t ${r.in_force ? "" : "text-slate-400"}`}>
                <td className="py-1.5 pr-4">{r.name}</td>
                <td className="pr-4">{r.product ?? "flight"}</td>
                <td className="pr-4">{r.kind.replace("_", " ")}</td>
                <td className="pr-4">
                  {Number(r.percent) > 0 && `${Number(r.percent)} %`}{Number(r.percent) > 0 && Number(r.fixed_amount) > 0 && " + "}
                  {Number(r.fixed_amount) > 0 && money(r.fixed_amount, r.currency)}{r.per_passenger && " per passenger"}
                </td>
                <td className="pr-4">{Object.keys(r.conditions).length ? Object.entries(r.conditions).map(([k, v]) => `${COND_LABEL[k] ?? k} ${v.replaceAll("_", " ")}`).join(", ") : `all ${r.product === "flight" || !r.product ? "flights" : `${r.product}s`}`}</td>
                <td className="pr-4">{r.priority}</td>
                <td className="pr-4">{when(r.effective_from)}</td>
                <td className="pr-4">{r.in_force ? "in force" : `ended ${when(r.effective_to)}`}</td>
                <td>
                  {r.in_force && canManage && (
                    <ActionForm action={endRule}><Hidden tenantId={b.id} /><input type="hidden" name="rule_id" value={r.id} /><Submit tone="plain">Stop</Submit></ActionForm>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
