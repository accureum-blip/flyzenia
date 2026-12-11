import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { money } from "@/lib/format";
import { permissionCodes, requireMe } from "@/lib/session";
import { Loading } from "../../desk/ui";
import { createPlan, togglePlan } from "../actions";

export default function PlansPage() {
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">Subscription plans</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          A brand pays the monthly fee (prorated, nothing during a trial), a fee per ticketed booking beyond those included,
          and a share of ticketed sales. Terms are copied to a brand when it subscribes, so prices cannot change under it:
          to change prices, add a new plan and retire the old one.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Plans /></Suspense>
    </div>
  );
}

async function Plans() {
  const api = await serverApi();
  const [me, { data: plans, error }] = await Promise.all([requireMe(), api.GET("/v1/admin/subscription-plans")]);
  if (!plans) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const canManage = permissionCodes(me).includes("tenants.manage");
  return (
    <>
      <table className="text-sm">
        <thead><tr className="text-left text-slate-500"><th className="pr-4">Plan</th><th className="pr-4 text-right">Monthly</th><th className="pr-4 text-right">Included</th><th className="pr-4 text-right">Per booking</th><th className="pr-4 text-right">Of sales</th><th className="pr-4 text-right">Domains</th><th className="pr-4 text-right">Brands</th><th></th></tr></thead>
        <tbody>
          {plans.map((p) => (
            <tr key={p.id} className={`border-t ${p.is_active ? "" : "text-slate-400"}`}>
              <td className="py-1.5 pr-4"><strong>{p.name}</strong> <span className="font-mono text-xs">{p.code}</span>{p.description && <div className="text-xs text-slate-500">{p.description}</div>}</td>
              <td className="pr-4 text-right">{money(p.monthly_fee, p.currency)}</td>
              <td className="pr-4 text-right">{p.included_bookings}</td>
              <td className="pr-4 text-right">{money(p.booking_fee, p.currency)}</td>
              <td className="pr-4 text-right">{Number(p.sales_percent)} %</td>
              <td className="pr-4 text-right">{p.max_custom_domains}</td>
              <td className="pr-4 text-right">{p.subscribers}</td>
              <td>
                {canManage && (
                  <ActionForm action={togglePlan}>
                    <input type="hidden" name="plan_id" value={p.id} />
                    <input type="hidden" name="is_active" value={p.is_active ? "false" : "true"} />
                    <Submit tone="plain">{p.is_active ? "Retire" : "Offer again"}</Submit>
                  </ActionForm>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {canManage && (
        <ActionForm action={createPlan} className="grid max-w-3xl grid-cols-3 gap-3">
          <h2 className="col-span-3 font-semibold">New plan</h2>
          <Field label="Name"><input name="name" required minLength={2} className={inputClass} /></Field>
          <Field label="Code"><input name="code" required pattern="[a-z0-9][a-z0-9-]{1,39}" className={`${inputClass} font-mono`} /></Field>
          <Field label="Currency"><input name="currency" required pattern="[A-Za-z]{3}" defaultValue="EUR" className={`${inputClass} uppercase`} /></Field>
          <Field label="Monthly fee"><input name="monthly_fee" type="number" min="0" step="0.01" required className={inputClass} /></Field>
          <Field label="Bookings included"><input name="included_bookings" type="number" min="0" defaultValue="0" className={inputClass} /></Field>
          <Field label="Fee per extra booking"><input name="booking_fee" type="number" min="0" step="0.01" defaultValue="0" className={inputClass} /></Field>
          <Field label="Share of sales (%)"><input name="sales_percent" type="number" min="0" max="20" step="0.01" defaultValue="0" className={inputClass} /></Field>
          <Field label="Custom domains"><input name="max_custom_domains" type="number" min="0" max="50" defaultValue="3" className={inputClass} /></Field>
          <Field label="Description"><input name="description" maxLength={500} className={inputClass} /></Field>
          <div className="col-span-3"><Submit>Add plan</Submit></div>
        </ActionForm>
      )}
    </>
  );
}
