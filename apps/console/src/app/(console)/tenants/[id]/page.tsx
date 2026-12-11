import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { BillTable } from "@/components/billing-ui";
import { money, when } from "@/lib/format";
import { permissionCodes, requireMe } from "@/lib/session";
import { StatusPill } from "../../brand/ui";
import { Loading } from "../../desk/ui";
import { activateTenant, changePlan, suspendTenant, updateTenant } from "../actions";

export default function TenantPage({ params }: PageProps<"/tenants/[id]">) {
  return <Suspense fallback={<Loading />}><Tenant params={params} /></Suspense>;
}

async function Tenant({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const path = { tenant_id: id };
  const [me, { data: t, error }, { data: plans }, { data: users }, { data: bills }] = await Promise.all([
    requireMe(),
    api.GET("/v1/tenants/{tenant_id}", { params: { path } }),
    api.GET("/v1/admin/subscription-plans"),
    api.GET("/v1/tenants/{tenant_id}/users", { params: { path } }),
    api.GET("/v1/tenants/{tenant_id}/bills", { params: { path } }),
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
          {t.storefront_url && <a href={t.storefront_url} target="_blank" rel="noreferrer" className="text-indigo-600 hover:underline">{t.storefront_url} ↗</a>}
        </div>
        <p className="text-slate-600">
          {t.legal_name ?? t.name} · code <span className="font-mono">{t.code}</span> · {t.contact_email ?? "no contact"} · created {when(t.created_at)}
          {t.activated_at && <> · live since {when(t.activated_at)}</>}
        </p>
        {t.status_reason && <p className="text-red-700">Suspended: {t.status_reason}</p>}
        {t.kind === "white_label" && (
          <p className="flex flex-wrap gap-3">
            <Link href={brand("/brand")} className="text-indigo-600 hover:underline">Theme &amp; settings</Link>
            <Link href={brand("/brand/domains")} className="text-indigo-600 hover:underline">Domains ({t.domains.length})</Link>
            <Link href={brand("/brand/pricing")} className="text-indigo-600 hover:underline">Pricing</Link>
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
        <section>
          <h2 className="mb-2 font-semibold">Subscription bills</h2>
          <BillTable rows={bills ?? []} />
        </section>
      )}
    </div>
  );
}
