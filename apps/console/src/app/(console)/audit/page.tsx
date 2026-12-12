import type { paths, Schemas } from "@flyzenia/api-client";
import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { when } from "@/lib/format";
import { requireMe } from "@/lib/session";

type ListQuery = NonNullable<paths["/v1/admin/audit-logs"]["get"]["parameters"]["query"]>;
type Entry = Schemas["AuditLogEntry"];
type Query = Record<string, string | string[] | undefined>;
const one = (q: Query, k: string) => (Array.isArray(q[k]) ? q[k]?.[0] : (q[k] as string | undefined)) || undefined;
const PAGE = 50;
const FILTERS = ["resource_type", "action", "tenant_id", "actor_user_id", "q", "from", "to", "resource_id"] as const;

/** Console pages for audited resources (staff only; other viewers see plain ids). */
const LINKS: Record<string, string> = {
  booking: "/bookings/", customer: "/customers/", user: "/users/", partner: "/partners/", tenant: "/tenants/",
  support_ticket: "/support/", api_client: "/api-clients/", marketing_channel: "/marketing/",
  pricing_profile: "/pricing/", invoice: "/finance/invoices/",
};

export default function AuditPage({ searchParams }: PageProps<"/audit">) {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Audit log</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Every change made on the platform: who did what, to which record, and when, with the values before and after.
          Entries cannot be edited or deleted. Personal data is redacted before it is recorded.
        </p>
      </div>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}><Audit searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function Audit({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const query: ListQuery = {
    resource_type: one(q, "resource_type") ?? null, action: one(q, "action") ?? null,
    tenant_id: one(q, "tenant_id") ?? null, actor_user_id: one(q, "actor_user_id") ?? null,
    q: one(q, "q") ?? null, from: one(q, "from") ?? null, to: one(q, "to") ?? null,
    resource_id: one(q, "resource_id") ?? null,
    before_id: one(q, "before_id") ? Number(one(q, "before_id")) : null, limit: PAGE,
  };
  const api = await serverApi();
  const [me, { data, error }, { data: facets }] = await Promise.all([
    requireMe(),
    api.GET("/v1/admin/audit-logs", { params: { query } }),
    api.GET("/v1/admin/audit-logs/facets"),
  ]);
  if (error || !data) return <p className="text-sm text-red-600">You do not have access to the audit log.</p>;
  const staff = me.actor_type === "platform_staff";
  const types = facets?.resource_types ?? [];
  const actions = types.find((t) => t.resource_type === query.resource_type)?.actions
    ?? [...new Set(types.flatMap((t) => t.actions.map((a) => `${a.split(".")[0]}.`)))].sort();

  const link = (o: Record<string, string | number | null | undefined>) => {
    const base: Record<string, string | number | null | undefined> = Object.fromEntries(FILTERS.map((k) => [k, query[k]]));
    const p = new URLSearchParams(Object.entries({ ...base, ...o }).filter(([, v]) => v !== null && v !== undefined && v !== "").map(([k, v]) => [k, String(v)]));
    return `/audit?${p}`;
  };
  const active = FILTERS.filter((k) => query[k]);

  return (
    <div className="flex flex-col gap-4 text-sm">
      <form className="flex flex-wrap items-end gap-3">
        {query.actor_user_id && <input type="hidden" name="actor_user_id" value={query.actor_user_id} />}
        {query.resource_id && <input type="hidden" name="resource_id" value={query.resource_id} />}
        <input name="q" defaultValue={query.q ?? ""} placeholder="Action, record id or correlation id" className="w-72 rounded-lg border px-3 py-1.5" />
        <select name="resource_type" defaultValue={query.resource_type ?? ""} className="rounded-lg border px-3 py-1.5" aria-label="Record type">
          <option value="">All record types</option>
          {types.map((t) => <option key={t.resource_type} value={t.resource_type}>{t.resource_type.replaceAll("_", " ")} ({t.entries})</option>)}
        </select>
        <select name="action" defaultValue={query.action ?? ""} className="rounded-lg border px-3 py-1.5" aria-label="Action">
          <option value="">Any action</option>
          {actions.map((a) => <option key={a} value={a}>{a.endsWith(".") ? `${a}*` : a}</option>)}
        </select>
        {(facets?.tenants.length ?? 0) > 1 && (
          <select name="tenant_id" defaultValue={query.tenant_id ?? ""} className="rounded-lg border px-3 py-1.5" aria-label="Brand">
            <option value="">All brands</option>
            {facets?.tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </select>
        )}
        <label className="flex flex-col gap-0.5 text-xs text-slate-500">From<input type="date" name="from" defaultValue={query.from ?? ""} className="rounded-lg border px-2 py-1 text-sm text-slate-900" /></label>
        <label className="flex flex-col gap-0.5 text-xs text-slate-500">To<input type="date" name="to" defaultValue={query.to ?? ""} className="rounded-lg border px-2 py-1 text-sm text-slate-900" /></label>
        <button className="rounded-lg bg-slate-900 px-3 py-1.5 text-white">Filter</button>
        {active.length > 0 && <Link href="/audit" className="py-1.5 text-indigo-600 hover:underline">Clear</Link>}
      </form>

      {(query.actor_user_id || query.resource_id) && (
        <p className="text-xs text-slate-500">
          {query.actor_user_id && <>Changes by <b>{data[0]?.actor_name ?? data[0]?.actor_email ?? "one user"}</b>. </>}
          {query.resource_id && <>History of record <code>{query.resource_id}</code>. </>}
          <Link href={link({ actor_user_id: null, resource_id: null, before_id: null })} className="text-indigo-600 hover:underline">Show everyone</Link>
        </p>
      )}

      {!data.length ? <p className="text-slate-500">No entries match.</p> : (
        <div className="flex flex-col divide-y rounded-xl border bg-white shadow-xs">
          {data.map((e) => <Row key={e.id} e={e} staff={staff} link={link} />)}
        </div>
      )}

      <div className="flex gap-4">
        {query.before_id && <Link href={link({ before_id: null })} className="text-indigo-600 hover:underline">← Newest</Link>}
        {data.length === PAGE && <Link href={link({ before_id: data[data.length - 1].id })} className="text-indigo-600 hover:underline">Older →</Link>}
      </div>
    </div>
  );
}

function actorLabel(e: Entry): string {
  if (e.actor_name || e.actor_email) return e.actor_name ?? e.actor_email ?? "";
  if (e.actor_api_client_id) return "API client";
  if (e.actor_type === "platform_staff") return "Platform staff";
  if (!e.actor_type || e.actor_type === "system") return "System";
  return e.actor_type.replaceAll("_", " ");
}

function Row({ e, staff, link }: { e: Entry; staff: boolean; link: (o: Record<string, string | null>) => string }) {
  const target = staff && e.resource_id && LINKS[e.resource_type] ? `${LINKS[e.resource_type]}${e.resource_id}` : null;
  const changes = diff(e.before_data, e.after_data);
  const hasDetail = changes.length > 0 || Object.keys(e.metadata ?? {}).length > 0 || e.ip_address || e.correlation_id;
  return (
    <details className="group px-4 py-2.5 open:bg-slate-50/60">
      <summary className={`flex flex-wrap items-baseline gap-x-4 gap-y-1 ${hasDetail ? "cursor-pointer" : "list-none"}`}>
        <span className="w-36 shrink-0 text-slate-500">{when(e.occurred_at)}</span>
        <span className="w-64 shrink-0 font-mono text-xs">{e.action}</span>
        <span className="min-w-48 flex-1">
          <span className="text-slate-500">{e.resource_type.replaceAll("_", " ")}</span>{" "}
          {e.resource_id && (target
            ? <Link href={target} className="font-mono text-xs text-indigo-600 hover:underline">{short(e.resource_id)}</Link>
            : <span className="font-mono text-xs">{short(e.resource_id)}</span>)}
        </span>
        <span className="w-48 shrink-0 truncate">
          {e.actor_user_id
            ? <Link href={link({ actor_user_id: e.actor_user_id, before_id: null })} className="hover:underline" title="Show this person's changes">{actorLabel(e)}</Link>
            : <span className="text-slate-500">{actorLabel(e)}</span>}
        </span>
        <span className="w-40 shrink-0 truncate text-xs text-slate-500">{e.tenant_name ?? ""}</span>
      </summary>
      {hasDetail && (
        <div className="mt-3 flex flex-col gap-3 pb-1 pl-40">
          {changes.length > 0 && (
            <table className="w-full max-w-4xl text-xs">
              <thead><tr className="text-left text-slate-500"><th className="w-56 pr-3">Field</th><th className="pr-3">Before</th><th>After</th></tr></thead>
              <tbody>
                {changes.map(([k, b, a]) => (
                  <tr key={k} className="border-t align-top">
                    <td className="py-1 pr-3 font-mono">{k}</td>
                    <td className="pr-3 font-mono text-red-700/80"><Value v={b} /></td>
                    <td className="font-mono text-emerald-700"><Value v={a} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {Object.keys(e.metadata ?? {}).length > 0 && (
            <div className="text-xs"><span className="text-slate-500">Details: </span><code className="break-all">{JSON.stringify(e.metadata)}</code></div>
          )}
          <div className="flex flex-wrap gap-x-6 gap-y-1 text-xs text-slate-500">
            {e.resource_id && <Link href={link({ resource_id: e.resource_id, resource_type: e.resource_type, before_id: null })} className="text-indigo-600 hover:underline">Full history of this record</Link>}
            {e.correlation_id && <Link href={link({ q: e.correlation_id, before_id: null })} className="hover:underline">Request <code>{short(e.correlation_id)}</code></Link>}
            {e.ip_address && <span>IP {e.ip_address}</span>}
            {e.user_agent && <span className="max-w-xl truncate" title={e.user_agent}>{e.user_agent}</span>}
            {e.actor_email && <span>{e.actor_email}</span>}
          </div>
        </div>
      )}
    </details>
  );
}

function short(id: string) {
  return /^[0-9a-f]{8}-[0-9a-f-]{27}$/.test(id) ? `${id.slice(0, 8)}…` : id;
}

function Value({ v }: { v: unknown }) {
  if (v === undefined) return <span className="text-slate-300">—</span>;
  if (v === null) return <span className="text-slate-400">null</span>;
  return <span className="break-all">{typeof v === "string" ? v : JSON.stringify(v)}</span>;
}

/** Top-level fields that differ between before and after (all fields when only one side exists). */
function diff(before: unknown, after: unknown): [string, unknown, unknown][] {
  const obj = (x: unknown) => (x && typeof x === "object" && !Array.isArray(x) ? (x as Record<string, unknown>) : null);
  const b = obj(before), a = obj(after);
  if (!b && !a) {
    return before === undefined && after === undefined || (before === null && after === null) ? [] : [["value", before ?? undefined, after ?? undefined]];
  }
  const keys = [...new Set([...Object.keys(b ?? {}), ...Object.keys(a ?? {})])].sort();
  return keys
    .map((k) => [k, b ? b[k] : undefined, a ? a[k] : undefined] as [string, unknown, unknown])
    .filter(([, x, y]) => JSON.stringify(x) !== JSON.stringify(y));
}
