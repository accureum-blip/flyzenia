import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { inputClass } from "@/components/action-form";
import { CsvLink } from "@/components/finance-ui";
import { money } from "@/lib/format";
import { Loading, one, type Query } from "../../desk/ui";
import { NotCorporate } from "../ui";

export default function SpendPage({ searchParams }: PageProps<"/corporate/spend">) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Spend by cost centre</h1>
      <Suspense fallback={<Loading />}><Spend searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function Spend({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const from = one(q, "from");
  const to = one(q, "to");
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/corporate/spend", { params: { query: { from: from ?? null, to: to ?? null } } });
  if (!data) return <NotCorporate error={error} />;
  return (
    <div className="flex flex-col gap-4 text-sm">
      <form className="flex items-end gap-2">
        <label className="flex flex-col gap-1"><span className="text-slate-600">From</span>
          <input name="from" type="date" defaultValue={data.date_from} className={inputClass} /></label>
        <label className="flex flex-col gap-1"><span className="text-slate-600">To</span>
          <input name="to" type="date" defaultValue={data.date_to} className={inputClass} /></label>
        <button className="rounded-lg border px-3 py-1.5">Show</button>
      </form>
      <p className="text-slate-500">
        Trips booked in this period, split as allocated when booked; refunds on cancelled trips are taken off.{" "}
        <CsvLink path="/v1/corporate/spend" query={{ from: data.date_from, to: data.date_to }} />
      </p>
      {data.lines.length === 0 ? <p className="text-slate-500">No spend in this period.</p> : (
        <table className="max-w-5xl">
          <thead>
            <tr className="text-left text-slate-500"><th className="pr-4">Cost centre</th><th className="pr-4">Project</th><th className="pr-4 text-right">Trips</th><th className="pr-4 text-right">Cancelled</th><th className="pr-4 text-right">Booked</th><th className="pr-4 text-right">Refunded</th><th className="text-right">Net spend</th></tr>
          </thead>
          <tbody>
            {data.lines.map((l) => (
              <tr key={l.cost_centre_id + (l.project_code ?? "")} className="border-t">
                <td className="py-1.5 pr-4">{l.cost_centre_code} · {l.cost_centre_name}</td>
                <td className="pr-4">{l.project_code ?? "—"}</td>
                <td className="pr-4 text-right">{l.trips}</td>
                <td className="pr-4 text-right">{l.cancelled_trips || "—"}</td>
                <td className="pr-4 text-right">{money(l.gross, l.currency)}</td>
                <td className="pr-4 text-right">{Number(l.refunded) ? `−${money(l.refunded, l.currency)}` : "—"}</td>
                <td className="text-right">{money(l.amount, l.currency)}</td>
              </tr>
            ))}
            <tr className="border-t font-semibold"><td className="py-1.5 pr-4">Total</td><td /><td /><td /><td /><td /><td className="text-right">{money(data.total, data.currency)}</td></tr>
          </tbody>
        </table>
      )}
    </div>
  );
}
