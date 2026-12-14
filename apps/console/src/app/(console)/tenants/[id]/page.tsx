import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { BillTable } from "@/components/billing-ui";
import { money, when } from "@/lib/format";
import { PRODUCTS } from "@/lib/products";
import { permissionCodes, requireMe } from "@/lib/session";
import { StatusPill } from "../../brand/ui";
import { Loading } from "../../desk/ui";
import { ThemeChecklist } from "@/components/theme-checklist";
import { activateTenant, changePlan, setAgencySupplier, setAllowedProducts, setTenantThemes, suspendTenant, updateTenant } from "../actions";

export default function TenantPage({ params }: PageProps<"/tenants/[id]">) {
  return <Suspense fallback={<Loading />}><Tenant params={params} /></Suspense>;
}

async function Tenant({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const path = { tenant_id: id };
  const [me, { data: t, error }, { data: plans }, { data: users }, { data: bills }, { data: suppliers }, { data: themes },
    { data: access }] = await Promise.all([
    requireMe(),
    api.GET("/v1/tenants/{tenant_id}", { params: { path } }),
    api.GET("/v1/admin/subscription-plans"),
    api.GET("/v1/tenants/{tenant_id}/users", { params: { path } }),
    api.GET("/v1/tenants/{tenant_id}/bills", { params: { path } }),
    api.GET("/v1/admin/tenants/{tenant_id}/suppliers", { params: { path } }),
    api.GET("/v1/admin/themes"),
    api.GET("/v1/admin/tenants/{tenant_id}/themes", { params: { path } }),
  ]);
  if (!t) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not found."}</p>;
  const canManage = permissionCodes(me).includes("tenants.manage");
  const hidden = <input type="hidden" name="tenant_id" value={t.id} />;
  const brand = (p: string) => `${p}?tenant=${t.id}`;
  return (
    <div className="flex flex-col gap-8 text-sm">
      <header className="flex flex-col gap-2">
        <div className="flex flex-wrap items-baseline gap-3">
          <h1 className="text-2xl font-semibold">{t.name}</h1>
          <StatusPill status={t.status} />
          {t.storefront_url && <a href={t.storefront_url} target="_blank" rel="noreferrer" className="text-indigo-600 hover:underline">Website: {t.storefront_url} ↗</a>}
          {t.crm_url && <a href={t.crm_url} target="_blank" rel="noreferrer" className="text-indigo-600 hover:underline">CRM: {t.crm_url} ↗</a>}
        </div>
        <p className="text-slate-600">
          {t.legal_name ?? t.name} · code <span className="font-mono">{t.code}</span> · {t.contact_email ?? "no contact"} · created {when(t.created_at)}
          {t.activated_at && <> · live since {when(t.activated_at)}</>}
        </p>
        {t.status_reason && <p className="text-red-700">Suspended: {t.status_reason}</p>}
        {t.kind === "white_label" && (
          <p className="flex flex-wrap gap-3">
            <Link href={brand("/brand")} className="text-indigo-600 hover:underline">Brand &amp; settings</Link>
            <Link href={brand("/brand/themes")} className="text-indigo-600 hover:underline">Theme{t.theme && <>: {t.theme.name}</>}</Link>
            <Link href={brand("/brand/domains")} className="text-indigo-600 hover:underline">Domains ({t.domains.length})</Link>
            <Link href={brand("/brand/pricing")} className="text-indigo-600 hover:underline">Markup &amp; fees</Link>
            <Link href={brand("/brand/users")} className="text-indigo-600 hover:underline">Users ({users?.length ?? 0})</Link>
            <Link href={brand("/brand/reports")} className="text-indigo-600 hover:underline">Sales</Link>
            <Link href={`/providers`} className="text-indigo-600 hover:underline">Supplier routing (scope: tenant {t.code})</Link>
          </p>
        )}
      </header>

      {canManage && t.kind === "white_label" && (
        <section className="flex flex-wrap items-start gap-8">
          {t.status !== "active" ? (
            <div className="flex flex-col gap-2">
              <h2 className="font-semibold">Go live</h2>
              {t.go_live_blockers.length > 0 && <p className="text-amber-700">{t.go_live_blockers.join("; ")}</p>}
              <ActionForm action={activateTenant}>{hidden}<Submit>Activate storefront</Submit></ActionForm>
            </div>
          ) : (
            <ActionForm action={suspendTenant} className="flex flex-col gap-2">
              {hidden}
              <h2 className="font-semibold">Suspend</h2>
              <Field label="Reason (shown to staff)"><input name="reason" required maxLength={500} className={`${inputClass} w-72`} /></Field>
              <div><Submit tone="danger">Take storefront offline</Submit></div>
            </ActionForm>
          )}
          <ActionForm action={changePlan} className="flex flex-col gap-2">
            {hidden}
            <h2 className="font-semibold">Plan</h2>
            <p>
              {t.subscription
                ? <>{t.subscription.plan_name} since {t.subscription.starts_on}: {money(t.subscription.monthly_fee, t.subscription.currency)}/month{t.subscription.in_trial && <> (trial to {t.subscription.trial_ends_on})</>}</>
                : "No plan"}
            </p>
            <div className="flex items-end gap-2">
              <select name="plan_code" className={inputClass} defaultValue={t.subscription?.plan_code}>
                {(plans ?? []).filter((p) => p.is_active).map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}
              </select>
              <Field label="Trial days"><input name="trial_days" type="number" min="0" max="90" defaultValue="0" className={`${inputClass} w-20`} /></Field>
              <Submit tone="plain">Change from today</Submit>
            </div>
          </ActionForm>
          <ActionForm action={updateTenant} className="flex flex-col gap-2">
            {hidden}
            <h2 className="font-semibold">Details</h2>
            <Field label="Name"><input name="name" defaultValue={t.name} className={inputClass} /></Field>
            <Field label="Legal name"><input name="legal_name" defaultValue={t.legal_name ?? ""} className={inputClass} /></Field>
            <Field label="Billing contact"><input name="contact_email" type="email" defaultValue={t.contact_email ?? ""} className={inputClass} /></Field>
            <div><Submit tone="plain">Save</Submit></div>
          </ActionForm>
        </section>
      )}

      {t.kind === "white_label" && (
        <section className="flex flex-col gap-3">
          <div>
            <h2 className="font-semibold">Agency access</h2>
            <p className="text-xs text-slate-500">What this agency may sell. They switch products and suppliers on or off within these limits.</p>
          </div>
          <ActionForm action={setAllowedProducts} className="flex flex-wrap items-end gap-4">
            {hidden}
            <fieldset className="flex flex-wrap gap-4" disabled={!canManage}>
              <legend className="mb-1 text-slate-600">Products</legend>
              {PRODUCTS.map((x) => (
                <label key={x.code} className="flex items-center gap-1.5" title={x.bookable ? undefined : `${x.label} are not bookable yet`}>
                  <input type="checkbox" name="allowed_products" value={x.code} defaultChecked={t.settings.allowed_products.includes(x.code)} />
                  {x.label}{!x.bookable && <span className="text-slate-400"> (coming)</span>}
                  {t.settings.products.includes(x.code) && <span className="text-xs text-emerald-700">on sale</span>}
                </label>
              ))}
            </fieldset>
            {canManage && <Submit tone="plain">Save products</Submit>}
          </ActionForm>
          <table className="w-full max-w-3xl">
            <thead><tr><th className="text-left">Supplier</th><th className="text-left">Product</th><th className="text-left">Platform</th><th className="text-left">Agency</th><th /></tr></thead>
            <tbody>
              {(suppliers ?? []).map((s) => (
                <tr key={s.provider_id}>
                  <td>{s.name} <span className="font-mono text-xs text-slate-500">{s.code}</span></td>
                  <td className="capitalize">{s.product}</td>
                  <td>{s.allowed ? <span className="text-emerald-700">Allowed</span> : <span className="text-red-700">Blocked</span>}</td>
                  <td>{s.allowed ? (s.brand_enabled ? "On" : "Switched off") : "–"}</td>
                  <td className="text-right">
                    {canManage && (
                      <ActionForm action={setAgencySupplier}>
                        {hidden}
                        <input type="hidden" name="provider_id" value={s.provider_id} />
                        <input type="hidden" name="allowed" value={String(!s.allowed)} />
                        <Submit tone={s.allowed ? "danger" : "plain"}>{s.allowed ? "Block" : "Allow"}</Submit>
                      </ActionForm>
                    )}
                  </td>
                </tr>
              ))}
              {(suppliers ?? []).length === 0 && <tr><td colSpan={5} className="text-slate-500">No suppliers are offered to agencies yet (Platform → Flight providers, white-label channel).</td></tr>}
            </tbody>
          </table>
        </section>
      )}

      {themes && access && (
        <section className="flex flex-col gap-3">
          <div>
            <h2 className="font-semibold">Website themes</h2>
            <p className="text-xs text-slate-500">
              The agency picks from these under My brand → Theme. Now using: <strong>{t.theme?.name ?? "none"}</strong>.
              Retired themes are not listed; manage the library under Platform → Website themes.
            </p>
          </div>
          {canManage ? (
            <ActionForm action={setTenantThemes} className="flex flex-col gap-3">
              {hidden}
              <ThemeChecklist themes={themes.filter((x) => x.status === "active" || access.theme_ids.includes(x.id))}
                checked={access.theme_ids} locked={access.current_theme_id} />
              <div><Submit tone="plain">Save themes</Submit></div>
            </ActionForm>
          ) : (
            <p>{themes.filter((x) => access.theme_ids.includes(x.id)).map((x) => x.name).join(", ")}</p>
          )}
        </section>
      )}

      {t.kind === "white_label" && (
        <section>
          <h2 className="mb-2 font-semibold">Subscription bills</h2>
          <BillTable rows={bills ?? []} />
        </section>
      )}
    </div>
  );
}
