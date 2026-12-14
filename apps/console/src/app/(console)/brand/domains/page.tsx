import { type Schemas, serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { Loading, type Query } from "../../desk/ui";
import { addDomain, checkCertificate, makePrimary, removeDomain, verifyDomain } from "../actions";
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
        Your storefront always answers on its platform address. To use your own domain (for example travel.yourcompany.com),
        ask for it here. Flyzenia reviews the request; once it is approved you are emailed the DNS records and they appear
        below: point the domain at our server&apos;s IP address with an A record (or a CNAME for a subdomain) and add the TXT
        record that proves it is yours. We check every few minutes for three days; HTTPS is set up automatically on the first
        visit once the domain is verified, and we check the certificate daily.
        {b.subscription && <> Your plan allows {b.subscription.max_custom_domains} custom domain(s); you have {custom}.</>}
      </p>
      {!b.branding.logo_url && (
        <p className="max-w-3xl rounded-lg border border-amber-200 bg-amber-50 p-3 text-amber-900">
          Add your logo and brand name under Theme &amp; settings before asking for a domain.
        </p>
      )}
      <ActionForm action={addDomain} className="flex items-end gap-3">
        <Hidden tenantId={b.id} />
        <Field label="Domain"><input name="domain" required placeholder="travel.example.com" className={`${inputClass} w-72`} /></Field>
        <Submit>Ask for domain</Submit>
      </ActionForm>
      <div className="flex flex-col gap-4">
        {b.domains.map((d) => (
          <div key={d.id} className="rounded-lg border p-3">
            <div className="flex flex-wrap items-center gap-3">
              <span className="font-mono font-medium">{d.domain}</span>
              <span className={`rounded-lg px-1.5 py-0.5 text-xs ${STATUS[d.status][1]}`}>{STATUS[d.status][0]}</span>
              {d.is_primary && <span className="rounded-lg bg-slate-900 px-1.5 py-0.5 text-xs text-white">primary</span>}
              {d.kind === "platform" && <span className="text-xs text-slate-500">platform address</span>}
              {d.certificate !== "not_applicable" && <Certificate d={d} />}
              <div className="ml-auto flex gap-2">
                {(d.status === "pending" || d.status === "failed") && (
                  <ActionForm action={verifyDomain}><Hidden tenantId={b.id} /><input type="hidden" name="domain_id" value={d.id} /><Submit tone="plain">Check now</Submit></ActionForm>
                )}
                {d.kind === "custom" && d.status === "verified" && (
                  <ActionForm action={checkCertificate}><Hidden tenantId={b.id} /><input type="hidden" name="domain_id" value={d.id} /><Submit tone="plain">Check HTTPS</Submit></ActionForm>
                )}
                {d.status === "verified" && !d.is_primary && (
                  <ActionForm action={makePrimary}><Hidden tenantId={b.id} /><input type="hidden" name="domain_id" value={d.id} /><Submit tone="plain">Make primary</Submit></ActionForm>
                )}
                {d.kind === "custom" && !d.is_primary && (
                  <ActionForm action={removeDomain}><Hidden tenantId={b.id} /><input type="hidden" name="domain_id" value={d.id} /><Submit tone="danger">Remove</Submit></ActionForm>
                )}
              </div>
            </div>
            {d.status === "requested" && (
              <p className="mt-2 text-xs text-slate-600">Asked {when(d.created_at)}. Flyzenia will review it; you will be emailed when it is approved.</p>
            )}
            {d.status === "rejected" && (
              <p className="mt-2 text-xs text-red-800">
                Not approved {when(d.reviewed_at)}: {d.review_note}. Remove it and ask again, or ask for another domain.
              </p>
            )}
            {d.status !== "verified" && d.dns_records.length > 0 && (
              <table className="mt-3 font-mono text-xs">
                <thead><tr className="text-left text-slate-500"><th className="pr-4">Type</th><th className="pr-4">Name</th><th className="pr-4">Value</th><th /></tr></thead>
                <tbody>
                  {d.dns_records.map((r) => (
                    <tr key={r.type}>
                      <td className="pr-4">{r.type}</td><td className="pr-4">{r.name}</td><td className="select-all pr-4">{r.value}</td>
                      <td className="font-sans text-slate-500">{r.alternative ? "or, instead of the A record (subdomains only)" : r.type === "A" ? "points the domain at our server" : r.type === "TXT" ? "proves the domain is yours" : ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {d.certificate_error && (
              <p className="mt-2 text-xs text-slate-600">HTTPS check {when(d.certificate_checked_at)}: {d.certificate_error}</p>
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

const STATUS: Record<Schemas["DomainOut"]["status"], [string, string]> = {
  requested: ["waiting for approval", "bg-amber-100 text-amber-800"],
  rejected: ["not approved", "bg-red-100 text-red-800"],
  pending: ["approved: waiting for DNS", "bg-amber-100 text-amber-800"],
  verified: ["verified", "bg-green-100 text-green-800"],
  failed: ["DNS not found", "bg-red-100 text-red-800"],
};

const CERT: Record<string, [string, string]> = {
  waiting: ["HTTPS pending", "bg-amber-100 text-amber-800"],
  active: ["HTTPS active", "bg-green-100 text-green-800"],
  expiring: ["HTTPS expiring soon", "bg-amber-100 text-amber-800"],
  error: ["HTTPS problem", "bg-red-100 text-red-800"],
};

function Certificate({ d }: { d: Schemas["DomainOut"] }) {
  const [label, tone] = CERT[d.certificate] ?? ["", ""];
  const title = d.certificate_expires_at
    ? `Valid until ${d.certificate_expires_at.slice(0, 10)}${d.certificate_issuer ? ` (${d.certificate_issuer})` : ""}`
    : d.certificate === "waiting" ? "Issued on the first visit after verification" : undefined;
  return (
    <span className={`rounded-lg px-1.5 py-0.5 text-xs ${tone}`} title={title}>
      {label}{d.certificate_expires_at && <> · until {d.certificate_expires_at.slice(0, 10)}</>}
    </span>
  );
}
