import type { paths } from "@flyzenia/api-client";
import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { when } from "@/lib/format";
import { CustomerStatus } from "./status";

type ListQuery = NonNullable<paths["/v1/admin/customers"]["get"]["parameters"]["query"]>;
type Query = Record<string, string | string[] | undefined>;
const one = (q: Query, k: string) => (Array.isArray(q[k]) ? q[k]?.[0] : (q[k] as string | undefined)) || undefined;
const PAGE = 50;

export default function CustomersPage({ searchParams }: PageProps<"/customers">) {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Customers</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Everyone who has booked: storefront shoppers (self-service) and agencies&apos; customers. Brand admins see
          their own brand&apos;s customers only. Passport numbers are always masked.
        </p>
      </div>
      <Suspense><Filters searchParams={searchParams} /></Suspense>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
        <CustomerTable searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Filters({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  return (
    <form className="flex flex-wrap gap-3 text-sm">
      <input name="q" defaultValue={one(q, "q") ?? ""} placeholder="Name, email or phone" className="w-72 rounded-lg border px-3 py-1.5" />
      <select name="source" defaultValue={one(q, "source") ?? ""} className="rounded-lg border px-3 py-1.5" aria-label="Source">
        <option value="">All sources</option>
        <option value="self_service">Self-service (storefront)</option>
        <option value="partner">Agency customers</option>
      </select>
      <select name="status" defaultValue={one(q, "status") ?? ""} className="rounded-lg border px-3 py-1.5" aria-label="Status">
        <option value="">Any status</option>
        <option value="active">Active</option><option value="suspended">Suspended</option><option value="closed">Closed</option>
      </select>
      <button className="rounded-lg bg-slate-900 px-3 py-1.5 text-white">Filter</button>
    </form>
  );
}

async function CustomerTable({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const offset = Math.max(0, Number(one(q, "offset") ?? 0) || 0);
  const query: ListQuery = {
    q: one(q, "q") ?? null, source: (one(q, "source") ?? null) as ListQuery["source"],
    status: (one(q, "status") ?? null) as ListQuery["status"], limit: PAGE, offset,
  };
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/admin/customers", { params: { query } });
  if (error || !data) return <p className="text-sm text-red-600">You do not have access to customers.</p>;
  if (!data.items.length) return <p className="text-sm text-slate-500">No customers match.</p>;

  const pageLink = (o: number) => {
    const p = new URLSearchParams(Object.entries({ q: query.q, source: query.source, status: query.status })
      .filter(([, v]) => v) as [string, string][]);
    p.set("offset", String(o));
    return `/customers?${p}`;
  };
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-slate-500">{data.total} customer{data.total === 1 ? "" : "s"}</p>
      <table className="text-sm">
        <thead>
          <tr className="text-left text-slate-500">
            <th className="pr-4">Name</th><th className="pr-4">Contact</th><th className="pr-4">Brand</th>
            <th className="pr-4">Source</th><th className="pr-4">Status</th><th className="pr-4 text-right">Bookings</th>
            <th className="pr-4">Last booking</th><th>Since</th>
          </tr>
        </thead>
        <tbody>
          {data.items.map((c) => (
            <tr key={c.id} className="border-t">
              <td className="py-1.5 pr-4">
                <Link href={`/customers/${c.id}`} className="font-medium text-indigo-600 hover:underline">{c.full_name}</Link>
                {c.customer_type === "company" && <span className="ml-1 text-xs text-slate-500">(company)</span>}
              </td>
              <td className="pr-4"><div>{c.email ?? "—"}</div><div className="text-xs text-slate-500">{c.phone}</div></td>
              <td className="pr-4">{c.tenant_name}</td>
              <td className="pr-4 text-xs">
                {c.source === "partner" ? <>Agency · {c.partner_name}</> : <>Self-service{c.has_login ? " · has login" : ""}</>}
              </td>
              <td className="pr-4"><CustomerStatus status={c.status} /></td>
              <td className="pr-4 text-right">{c.booking_count}</td>
              <td className="pr-4 text-slate-500">{c.last_booking_at ? when(c.last_booking_at) : "—"}</td>
              <td className="text-slate-500">{when(c.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex gap-3 text-sm">
        {offset > 0 && <Link href={pageLink(Math.max(0, offset - PAGE))} className="text-indigo-600 hover:underline">← Previous</Link>}
        {offset + PAGE < data.total && <Link href={pageLink(offset + PAGE)} className="text-indigo-600 hover:underline">Next →</Link>}
      </div>
    </div>
  );
}
