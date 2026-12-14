import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { permissionCodes, requireMe } from "@/lib/session";
import { ThemeChecklist } from "@/components/theme-checklist";
import { StatusPill } from "../brand/ui";
import { Loading } from "../desk/ui";
import { createTenant } from "./actions";

export default function TenantsPage() {
  return (
    <div className="flex flex-col gap-8">
      <header>
        <h1 className="text-2xl font-semibold">White-label brands</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Each brand has its own storefront, theme, domains, pricing, customers and bookings, and pays a monthly subscription.
          A new brand starts on its platform address; it goes live when you activate it.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Tenants /></Suspense>
    </div>
  );
}

async function Tenants() {
  const api = await serverApi();
  const [me, { data: tenants, error }, { data: plans }, { data: themes }] = await Promise.all([
    requireMe(), api.GET("/v1/admin/tenants"), api.GET("/v1/admin/subscription-plans"), api.GET("/v1/admin/themes"),
  ]);
  if (!tenants) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const canManage = permissionCodes(me).includes("tenants.manage");
  return (
    <>
      <table className="text-sm">
        <thead>
          <tr className="text-left text-slate-500"><th className="pr-4">Brand</th><th className="pr-4">Status</th><th className="pr-4">Domain</th><th className="pr-4">Currency</th><th className="pr-4">Plan</th><th className="pr-4 text-right">Bookings (30 d)</th></tr>
        </thead>
        <tbody>
          {tenants.map((t) => (
            <tr key={t.id} className="border-t">
              <td className="py-1.5 pr-4">
                <Link href={`/tenants/${t.id}`} className="text-indigo-600 hover:underline">{t.name}</Link>
                {t.kind === "platform" && <span className="ml-2 text-xs text-slate-500">platform</span>}
              </td>
              <td className="pr-4"><StatusPill status={t.status} /></td>
              <td className="pr-4 font-mono">{t.primary_domain ?? "—"}</td>
              <td className="pr-4">{t.default_currency}</td>
              <td className="pr-4">{t.plan_name ?? "—"}</td>
              <td className="pr-4 text-right">{t.bookings_30d}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {canManage && (
        <section>
          <h2 className="mb-2 font-semibold">Onboard a brand</h2>
          <ActionForm action={createTenant} className="grid max-w-3xl grid-cols-3 gap-3">
            <input type="hidden" name="action_key" value={newActionKey()} />
            <Field label="Brand name"><input name="name" required minLength={2} className={inputClass} /></Field>
            <Field label="Code (subdomain)"><input name="code" required pattern="[a-z0-9][a-z0-9-]{1,30}" className={`${inputClass} font-mono`} /></Field>
            <Field label="Legal name"><input name="legal_name" required minLength={2} className={inputClass} /></Field>
            <Field label="Billing contact email"><input name="contact_email" type="email" required className={inputClass} /></Field>
            <Field label="Default currency"><input name="default_currency" required pattern="[A-Za-z]{3}" defaultValue="EUR" className={`${inputClass} uppercase`} /></Field>
            <Field label="Plan">
              <select name="plan_code" className={inputClass}>
                {(plans ?? []).filter((p) => p.is_active).map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}
              </select>
            </Field>
            <Field label="Free trial (days)"><input name="trial_days" type="number" min="0" max="90" defaultValue="30" className={inputClass} /></Field>
            <Field label="Administrator name"><input name="admin_name" required minLength={2} className={inputClass} /></Field>
            <Field label="Administrator email"><input name="admin_email" type="email" required className={inputClass} /></Field>
            <div className="col-span-3">
              <ThemeChecklist themes={(themes ?? []).filter((x) => x.status === "active")} />
              <p className="mt-1 text-xs text-slate-500">All ticked by default. The website starts on Horizon Classic if it is ticked, otherwise the first ticked theme.</p>
            </div>
            <div className="col-span-3"><Submit>Create brand and invite administrator</Submit></div>
          </ActionForm>
        </section>
      )}
    </>
  );
}
