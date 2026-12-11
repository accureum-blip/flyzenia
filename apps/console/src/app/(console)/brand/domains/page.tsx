import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { Loading, type Query } from "../../desk/ui";
import { addDomain, makePrimary, removeDomain, verifyDomain } from "../actions";
import { BrandHeader, brandContext, Hidden, Refused } from "../ui";

export default function DomainsPage({ searchParams }: PageProps<"/brand/domains">) {
  return <Suspense fallback={<Loading />}><Domains searchParams={searchParams} /></Suspense>;
}

async function Domains({ searchParams }: { searchParams: Promise<Query> }) {
  const { tenantId, suffix } = await brandContext(await searchParams);
  const api = await serverApi();
  const { data: b, error } = await api.GET("/v1/tenants/{tenant_id}", { params: { path: { tenant_id: tenantId } } });
  if (!b) return <Refused error={error} />;
  const custom = b.domains.filter((d) => d.kind === "custom").length;
  return (
    <div className="flex flex-col gap-6 text-sm">
      <BrandHeader brand={b} suffix={suffix} active="/brand/domains" />
      <p className="max-w-3xl text-slate-600">
        Your storefront always answers on its platform address. To use your own domain, add it, publish the two DNS records
        shown, then check. We look again every few minutes for three days; the certificate is issued automatically on the
        first visit once the domain is verified.
        {b.subscription && <> Your plan allows {b.subscription.max_custom_domains} custom domain(s); you have {custom}.</>}
      </p>
      <ActionForm action={addDomain} className="flex items-end gap-3">
        <Hidden tenantId={b.id} />
        <Field label="Domain"><input name="domain" required placeholder="travel.example.com" className={`${inputClass} w-72`} /></Field>
        <Submit>Add domain</Submit>
      </ActionForm>
      <div className="flex flex-col gap-4">
        {b.domains.map((d) => (
          <div key={d.id} className="rounded-lg border p-3">
            <div className="flex flex-wrap items-center gap-3">
              <span className="font-mono font-medium">{d.domain}</span>
              <span className={`rounded-lg px-1.5 py-0.5 text-xs ${d.status === "verified" ? "bg-green-100 text-green-800" : d.status === "failed" ? "bg-red-100 text-red-800" : "bg-amber-100 text-amber-800"}`}>{d.status}</span>
              {d.is_primary && <span className="rounded-lg bg-slate-900 px-1.5 py-0.5 text-xs text-white">primary</span>}
              {d.kind === "platform" && <span className="text-xs text-slate-500">platform address</span>}
              <div className="ml-auto flex gap-2">
                {d.status !== "verified" && (
                  <ActionForm action={verifyDomain}><Hidden tenantId={b.id} /><input type="hidden" name="domain_id" value={d.id} /><Submit tone="plain">Check now</Submit></ActionForm>
                )}
                {d.status === "verified" && !d.is_primary && (
                  <ActionForm action={makePrimary}><Hidden tenantId={b.id} /><input type="hidden" name="domain_id" value={d.id} /><Submit tone="plain">Make primary</Submit></ActionForm>
                )}
                {d.kind === "custom" && !d.is_primary && (
                  <ActionForm action={removeDomain}><Hidden tenantId={b.id} /><input type="hidden" name="domain_id" value={d.id} /><Submit tone="danger">Remove</Submit></ActionForm>
                )}
              </div>
            </div>
            {d.status !== "verified" && d.dns_records.length > 0 && (
              <table className="mt-3 font-mono text-xs">
                <thead><tr className="text-left text-slate-500"><th className="pr-4">Type</th><th className="pr-4">Name</th><th>Value</th></tr></thead>
                <tbody>
                  {d.dns_records.map((r) => (
                    <tr key={r.type}><td className="pr-4">{r.type}</td><td className="pr-4">{r.name}</td><td className="select-all">{r.value}</td></tr>
                  ))}
                </tbody>
              </table>
            )}
            {d.last_error && d.status !== "verified" && (
              <p className="mt-2 text-xs text-slate-600">Last check {when(d.last_checked_at)}: {d.last_error}</p>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
