import { type Schemas, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { permissionCodes, requireMe } from "@/lib/session";
import { Loading } from "../../desk/ui";
import { approveDomain, rejectDomain } from "../actions";

const FILTERS = [["requested", "Waiting for approval"], ["pending", "Approved, waiting for DNS"], ["verified", "Live"],
  ["rejected", "Rejected"], ["all", "All"]] as const;

function filterHref(status: (typeof FILTERS)[number][0]) {
  return status === "requested" ? "/tenants/domains" : `/tenants/domains?status=${status}`;
}

export default function DomainRequestsPage({ searchParams }: PageProps<"/tenants/domains">) {
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">Domain requests</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Agencies ask for their own domain once they have added their logo and brand name. Check the brand and that the
          domain belongs to the agency, then approve it: the agency is emailed an A record to the server&apos;s IP (or a CNAME
          for a subdomain) and a TXT record proving ownership, and the site goes live with HTTPS once the records are in
          place. Rejecting needs a reason, which the agency sees.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Requests searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function Requests({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const q = await searchParams;
  const status = FILTERS.find(([s]) => s === q.status)?.[0] ?? "requested";
  const api = await serverApi();
  const [me, { data: rows, error }] = await Promise.all([
    requireMe(), api.GET("/v1/admin/domain-requests", { params: { query: { status } } }),
  ]);
  if (!rows) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const canManage = permissionCodes(me).includes("tenants.manage");
  return (
    <div className="flex flex-col gap-4 text-sm">
      <nav className="flex flex-wrap gap-2">
        {FILTERS.map(([s, label]) => (
          <Link key={s} href={filterHref(s)}
            className={`rounded-lg border px-2.5 py-1 ${s === status ? "border-slate-900 bg-slate-900 text-white" : "text-slate-700"}`}>
            {label}
          </Link>
        ))}
      </nav>
      {rows.length === 0 && <p className="text-slate-500">Nothing here.</p>}
      {rows.map((r) => <Request key={r.id} r={r} canManage={canManage} />)}
    </div>
  );
}

function Request({ r, canManage }: { r: Schemas["DomainRequest"]; canManage: boolean }) {
  return (
    <div className="flex flex-wrap items-start gap-4 rounded-lg border p-3">
      <div className="flex h-12 w-28 items-center justify-center rounded-lg border bg-white p-1">
        {r.logo_url
          // eslint-disable-next-line @next/next/no-img-element -- logo from the storage host
          ? <img src={r.logo_url} alt="" className="max-h-full max-w-full object-contain" />
          : <span className="text-xs text-slate-400">no logo</span>}
      </div>
      <div className="flex min-w-64 flex-1 flex-col gap-0.5">
        <span className="font-mono font-medium">{r.domain}</span>
        <span>
          <Link href={`/tenants/${r.tenant_id}`} className="underline">{r.display_name}</Link>
          <span className="text-slate-500"> · {r.tenant_name} ({r.tenant_code}, {r.tenant_status})</span>
        </span>
        <span className="text-xs text-slate-500">
          Asked {when(r.created_at)}{r.requested_by && <> by {r.requested_by}</>}
          {r.reviewed_at && <> · reviewed {when(r.reviewed_at)}</>}
          {r.status !== "requested" && <> · {r.status}</>}
        </span>
        {r.review_note && <span className="text-xs text-slate-600">Note: {r.review_note}</span>}
        {r.last_error && r.status === "pending" && <span className="text-xs text-slate-600">Last DNS check: {r.last_error}</span>}
      </div>
      {canManage && r.status === "requested" && (
        <div className="flex flex-col gap-2">
          <ActionForm action={approveDomain} className="flex gap-2">
            <input type="hidden" name="domain_id" value={r.id} />
            <Submit>Approve</Submit>
          </ActionForm>
          <ActionForm action={rejectDomain} className="flex gap-2">
            <input type="hidden" name="domain_id" value={r.id} />
            <input name="note" required minLength={3} maxLength={500} placeholder="Reason shown to the agency" className={`${inputClass} w-64`} />
            <Submit tone="danger">Reject</Submit>
          </ActionForm>
        </div>
      )}
    </div>
  );
}
