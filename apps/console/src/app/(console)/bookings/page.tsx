import type { paths } from "@flyzenia/api-client";
import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { money, StatusBadge, STATUSES, when } from "@/lib/format";

type ListQuery = paths["/v1/admin/bookings"]["get"]["parameters"]["query"];
type Query = Record<string, string | string[] | undefined>;
const one = (q: Query, k: string) => (Array.isArray(q[k]) ? q[k]?.[0] : (q[k] as string | undefined)) || undefined;

export default function BookingsPage({ searchParams }: PageProps<"/bookings">) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Bookings</h1>
      <form className="flex gap-3 text-sm">
        <input name="reference" placeholder="Reference (FZ…)" className="rounded-lg border px-3 py-1.5" />
        <select name="status" defaultValue="" className="rounded-lg border px-3 py-1.5" aria-label="Status">
          <option value="">Any status</option>
          {STATUSES.map((s) => <option key={s} value={s}>{s.replaceAll("_", " ")}</option>)}
        </select>
        <select name="channel" defaultValue="" className="rounded-lg border px-3 py-1.5" aria-label="Channel">
          <option value="">Any channel</option>
          <option value="b2c">B2C</option><option value="white_label">White-label</option>
          <option value="b2b">B2B</option><option value="api">API</option>
        </select>
        <select name="balance" defaultValue="" className="rounded-lg border px-3 py-1.5" aria-label="Balance">
          <option value="">Any balance</option>
          <option value="due">Cruise balance unpaid</option>
          <option value="overdue">Cruise balance overdue</option>
        </select>
        <button className="rounded-lg bg-slate-900 px-3 py-1.5 text-white">Filter</button>
      </form>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
        <BookingTable searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function BookingTable({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const api = await serverApi();
  const query = {
    status: one(q, "status"), reference: one(q, "reference"), channel: one(q, "channel"),
    balance: one(q, "balance"), limit: 100,
  } as ListQuery;
  const { data, error } = await api.GET("/v1/admin/bookings", { params: { query } });
  if (error || !data) return <p className="text-sm text-red-600">You do not have access to bookings.</p>;
  if (!data.length) return <p className="text-sm text-slate-500">No bookings match.</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-4">Reference</th><th className="pr-4">Status</th><th className="pr-4">Channel</th>
          <th className="pr-4">Route</th><th className="pr-4">Departs</th><th className="pr-4">Lead passenger</th><th className="pr-4">Provider</th>
          <th className="pr-4 text-right">Total</th><th>Created</th>
        </tr>
      </thead>
      <tbody>
        {data.map((b) => (
          <tr key={b.id} className="border-t">
            <td className="py-1.5 pr-4 font-mono"><Link href={`/bookings/${b.id}`} className="font-medium text-indigo-600 hover:underline">{b.reference}</Link></td>
            <td className="pr-4"><StatusBadge status={b.status} />
              {b.balance_due_at && (
                <span className={`ml-2 text-xs ${new Date(b.balance_due_at) < new Date() ? "font-semibold text-red-700" : "text-amber-700"}`}>
                  balance due {when(b.balance_due_at)}
                </span>
              )}
            </td>
            <td className="pr-4">{b.sales_channel}</td>
            <td className="pr-4">{b.title ? `${b.product}: ${b.title} (${b.origin})` : `${b.origin}→${b.destination}`}</td>
            <td className="pr-4">{when(b.departure_at)}</td>
            <td className="pr-4">{b.lead_passenger}</td>
            <td className="pr-4 text-slate-600">{b.provider_name ?? "—"}</td>
            <td className="pr-4 text-right">{money(b.total_amount, b.currency)}</td>
            <td className="text-slate-500">{when(b.created_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
