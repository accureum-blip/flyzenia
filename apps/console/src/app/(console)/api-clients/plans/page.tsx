import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { money } from "@/lib/format";
import { Loading } from "../../desk/ui";
import { createApiPlan, toggleApiPlan } from "../actions";

export default function ApiPlansPage() {
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">API plans</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          A plan sets an API client&apos;s rate limit, optional daily search cap and prices. Terms are copied when a client
          subscribes, so to change prices create a new plan and move clients to it.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Plans /></Suspense>
    </div>
  );
}

async function Plans() {
  const api = await serverApi();
  const { data: plans, error } = await api.GET("/v1/admin/api-plans");
  if (!plans) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  return (
    <>
      <table className="text-sm">
        <thead>
          <tr className="text-left text-slate-500"><th className="pr-4">Plan</th><th className="pr-4 text-right">Monthly</th><th className="pr-4 text-right">Included requests</th><th className="pr-4 text-right">Per 1,000 more</th><th className="pr-4 text-right">Per booking</th><th className="pr-4 text-right">Per minute</th><th className="pr-4 text-right">Searches a day</th><th className="pr-4 text-right">Clients</th><th></th></tr>
        </thead>
        <tbody>
          {plans.map((p) => (
            <tr key={p.id} className={`border-t ${p.is_active ? "" : "text-slate-400"}`}>
              <td className="py-1.5 pr-4">{p.name} <span className="font-mono text-xs text-slate-500">{p.code}</span></td>
              <td className="pr-4 text-right">{money(p.monthly_fee, p.currency)}</td>
              <td className="pr-4 text-right">{p.included_requests.toLocaleString()}</td>
              <td className="pr-4 text-right">{money(p.overage_per_1000, p.currency)}</td>
              <td className="pr-4 text-right">{money(p.booking_fee, p.currency)}</td>
              <td className="pr-4 text-right">{p.requests_per_minute}</td>
              <td className="pr-4 text-right">{p.searches_per_day?.toLocaleString() ?? "no cap"}</td>
              <td className="pr-4 text-right">{p.subscribers}</td>
              <td>
                <ActionForm action={toggleApiPlan}>
                  <input type="hidden" name="plan_id" value={p.id} /><input type="hidden" name="active" value={String(!p.is_active)} />
                  <Submit tone="plain">{p.is_active ? "Retire" : "Offer again"}</Submit>
                </ActionForm>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <section>
        <h2 className="mb-2 font-semibold">New plan</h2>
        <ActionForm action={createApiPlan} className="grid max-w-3xl grid-cols-4 gap-3">
          <Field label="Code"><input name="code" required pattern="[a-z0-9][a-z0-9-]{1,39}" className={`${inputClass} font-mono`} /></Field>
          <Field label="Name"><input name="name" required minLength={2} className={inputClass} /></Field>
          <Field label="Currency"><input name="currency" required pattern="[A-Za-z]{3}" defaultValue="GBP" className={`${inputClass} uppercase`} /></Field>
          <Field label="Monthly fee"><input name="monthly_fee" type="number" min="0" step="0.01" required className={inputClass} /></Field>
          <Field label="Included requests / month"><input name="included_requests" type="number" min="0" defaultValue="10000" className={inputClass} /></Field>
          <Field label="Per 1,000 more"><input name="overage_per_1000" type="number" min="0" step="0.01" defaultValue="0" className={inputClass} /></Field>
          <Field label="Per ticketed booking"><input name="booking_fee" type="number" min="0" step="0.01" defaultValue="0" className={inputClass} /></Field>
          <Field label="Requests per minute"><input name="requests_per_minute" type="number" min="1" required defaultValue="60" className={inputClass} /></Field>
          <Field label="Searches per day (empty: no cap)"><input name="searches_per_day" type="number" min="1" className={inputClass} /></Field>
          <div className="col-span-3"><Field label="Description"><input name="description" maxLength={500} className={inputClass} /></Field></div>
          <div className="col-span-4"><Submit>Add plan</Submit></div>
        </ActionForm>
      </section>
    </>
  );
}
