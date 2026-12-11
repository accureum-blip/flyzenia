import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { inputClass } from "@/components/action-form";
import { CsvLink } from "@/components/finance-ui";
import { money, StatusBadge, STATUSES, when } from "@/lib/format";
import { Loading, one, type Query } from "../../desk/ui";
import { Refused } from "../ui";

export default function DownstreamSalesPage({ searchParams }: PageProps<"/reseller/bookings">) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Downstream sales</h1>
      <Suspense fallback={<Loading />}><Sales searchParams={searchParams} /></Suspense>
    </div>
  );
}

type Status = Exclude<(typeof STATUSES)[number], "pending_approval" | "approval_rejected">;

async function Sales({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const api = await serverApi();
  const [{ data: net }, { data, error }] = await Promise.all([
    api.GET("/v1/reseller/network"),
    api.GET("/v1/reseller/bookings", {
      params: {
        query: {
          partner_id: one(q, "partner") ?? null, status: (one(q, "status") ?? null) as Status | null,
          from: one(q, "from") ?? null, to: one(q, "to") ?? null, reference: one(q, "reference") ?? null,
        },
      },
    }),
  ]);
  if (!data) return <Refused error={error} />;
  return (
    <div className="flex flex-col gap-4 text-sm">
      <p className="max-w-3xl text-slate-600">
        Bookings made by partners below you. You see what they paid and your markup in it, but not their travellers,
        customers or their own margin.{" "}
        <CsvLink path="/v1/reseller/bookings" query={{ partner_id: one(q, "partner"), status: one(q, "status"), from: one(q, "from"),
          to: one(q, "to"), reference: one(q, "reference"), limit: "5000" }} />
      </p>
      <form className="flex flex-wrap items-end gap-2">
        <select name="partner" defaultValue={one(q, "partner") ?? ""} aria-label="Partner" className={inputClass}>
          <option value="">All partners</option>
          {(net?.downstream ?? []).map((d) => <option key={d.partner_id} value={d.partner_id}>{d.name}</option>)}
        </select>
        <select name="status" defaultValue={one(q, "status") ?? ""} aria-label="Status" className={inputClass}>
          <option value="">Any status</option>
          {STATUSES.filter((s) => !s.includes("approval")).map((s) => <option key={s} value={s}>{s.replaceAll("_", " ")}</option>)}
        </select>
        <input name="from" type="date" defaultValue={one(q, "from")} aria-label="From" className={inputClass} />
        <input name="to" type="date" defaultValue={one(q, "to")} aria-label="To" className={inputClass} />
        <input name="reference" defaultValue={one(q, "reference")} placeholder="Reference" aria-label="Reference" className={inputClass} />
        <button className="rounded-lg border px-3 py-1.5">Filter</button>
      </form>
      {data.length === 0 ? <p className="text-slate-500">No sales.</p> : (
        <table>
          <thead>
            <tr className="text-left text-slate-500">
              <th className="pr-4">Booking</th><th className="pr-4">Their ref</th><th className="pr-4">Partner</th><th className="pr-4">Status</th>
              <th className="pr-4">Route</th><th className="pr-4">Departs</th><th className="pr-4 text-right">Pax</th>
              <th className="pr-4 text-right">They paid</th><th className="pr-4 text-right">Your markup</th><th>Booked</th>
            </tr>
          </thead>
          <tbody>
            {data.map((b) => (
              <tr key={b.id} className="border-t">
                <td className="py-1.5 pr-4 font-mono">{b.reference}</td>
                <td className="pr-4">{b.downstream_reference ?? "—"}</td>
                <td className="pr-4">{b.partner_name}{b.depth > 1 ? <span className="text-slate-500"> (level {b.depth})</span> : null}</td>
                <td className="pr-4"><StatusBadge status={b.status} /></td>
                <td className="pr-4">{b.route}</td>
                <td className="pr-4">{when(b.departure_at)}</td>
                <td className="pr-4 text-right">{b.passengers}</td>
                <td className="pr-4 text-right">{money(b.net_amount, b.currency)}</td>
                <td className="pr-4 text-right">{money(b.my_markup_amount, b.currency)}{b.my_markup_status ? <span className="text-slate-500"> · {b.my_markup_status}</span> : null}</td>
                <td className="text-slate-500">{when(b.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
