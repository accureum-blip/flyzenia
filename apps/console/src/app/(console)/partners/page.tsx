import type { paths } from "@flyzenia/api-client";
import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { PartnerStatusBadge } from "@/components/partner-ui";
import { when } from "@/lib/format";

type ListQuery = paths["/v1/admin/partners"]["get"]["parameters"]["query"];
type Query = Record<string, string | string[] | undefined>;
const one = (q: Query, k: string) => (Array.isArray(q[k]) ? q[k]?.[0] : (q[k] as string | undefined)) || undefined;
const STATUSES = ["applied", "under_review", "active", "suspended", "rejected", "closed"];

export default function PartnersPage({ searchParams }: PageProps<"/partners">) {
  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">Partner accounts</h1>
        <Link href="/partners/new" className="rounded-lg bg-slate-900 px-3 py-1.5 text-sm text-white">New partner</Link>
      </div>
      <form className="flex gap-3 text-sm">
        <input name="q" placeholder="Name, code or contact email" className="w-72 rounded-lg border px-3 py-1.5" />
        <select name="status" defaultValue="" className="rounded-lg border px-3 py-1.5" aria-label="Status">
          <option value="">Any status</option>
          {STATUSES.map((s) => <option key={s} value={s}>{s.replaceAll("_", " ")}</option>)}
        </select>
        <select name="partner_type" defaultValue="" className="rounded-lg border px-3 py-1.5" aria-label="Type">
          <option value="">Any type</option>
          <option value="agency">Agency</option><option value="corporate">Corporate</option>
          <option value="wholesaler">Wholesaler</option>
        </select>
        <button className="rounded-lg bg-slate-900 px-3 py-1.5 text-white">Filter</button>
      </form>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
        <PartnerTable searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function PartnerTable({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const api = await serverApi();
  const query = { q: one(q, "q"), status: one(q, "status"), partner_type: one(q, "partner_type"), limit: 200 } as ListQuery;
  const { data, error } = await api.GET("/v1/admin/partners", { params: { query } });
  if (error || !data) return <p className="text-sm text-red-600">You do not have access to partner accounts.</p>;
  if (!data.length) return <p className="text-sm text-slate-500">No partners match.</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-4">Code</th><th className="pr-4">Name</th><th className="pr-4">Type</th>
          <th className="pr-4">Status</th><th className="pr-4">Country</th><th className="pr-4">Contact</th>
          <th className="pr-4">Source</th><th>Created</th>
        </tr>
      </thead>
      <tbody>
        {data.map((p) => (
          <tr key={p.id} className="border-t">
            <td className="py-1.5 pr-4 font-mono"><Link href={`/partners/${p.id}`} className="font-medium text-indigo-600 hover:underline">{p.partner_code}</Link></td>
            <td className="pr-4">{p.trading_name ?? p.legal_name}</td>
            <td className="pr-4">{p.partner_type}</td>
            <td className="pr-4"><PartnerStatusBadge status={p.status} /></td>
            <td className="pr-4">{p.country}</td>
            <td className="pr-4">{p.contact_email}</td>
            <td className="pr-4">{p.created_via}</td>
            <td className="text-slate-500">{when(p.created_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
