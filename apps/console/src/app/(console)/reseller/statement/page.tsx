import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { inputClass } from "@/components/action-form";
import { money } from "@/lib/format";
import { Loading, one, type Query } from "../../desk/ui";
import { Refused } from "../ui";

export default function ResellerStatementPage({ searchParams }: PageProps<"/reseller/statement">) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Reseller statement</h1>
      <Suspense fallback={<Loading />}><Statement searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function Statement({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const api = await serverApi();
  const { data: s, error } = await api.GET("/v1/reseller/statement", {
    params: { query: { from: one(q, "from") ?? null, to: one(q, "to") ?? null } },
  });
  if (!s) return <Refused error={error} />;
  return (
    <div className="flex flex-col gap-4 text-sm">
      <form className="flex items-end gap-2">
        <label className="flex flex-col gap-1"><span className="text-slate-600">From</span>
          <input name="from" type="date" defaultValue={s.date_from} className={inputClass} /></label>
        <label className="flex flex-col gap-1"><span className="text-slate-600">To</span>
          <input name="to" type="date" defaultValue={s.date_to} className={inputClass} /></label>
        <button className="rounded-lg border px-3 py-1.5">Show</button>
      </form>
      <p className="max-w-3xl text-slate-600">
        Your markup on downstream bookings ticketed in this period. Earned markup is paid into your wallet with your other
        earnings; it is kept if a booking is later cancelled.
      </p>
      <dl className="grid max-w-md grid-cols-[12rem_1fr] gap-y-1">
        <dt className="text-slate-500">Bookings</dt><dd>{s.bookings}</dd>
        <dt className="text-slate-500">Partners paid (net sales)</dt><dd>{money(s.net_sales, s.currency)}</dd>
        <dt className="text-slate-500">Your markup</dt><dd className="font-semibold">{money(s.my_markup, s.currency)}</dd>
        <dt className="text-slate-500">Not yet paid out</dt><dd>{money(s.earned_unpaid, s.currency)}</dd>
        <dt className="text-slate-500">Paid to your wallet</dt><dd>{money(s.paid, s.currency)}</dd>
      </dl>
      {s.lines.length === 0 ? <p className="text-slate-500">No downstream bookings were ticketed in this period.</p> : (
        <table className="max-w-4xl">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="pr-4">Partner</th><th className="pr-4 text-right">Level</th><th className="pr-4 text-right">Bookings</th>
              <th className="pr-4 text-right">Passengers</th><th className="pr-4 text-right">Net sales</th><th className="text-right">Your markup</th>
            </tr>
          </thead>
          <tbody>
            {s.lines.map((l) => (
              <tr key={l.partner_id} className="border-t">
                <td className="py-1.5 pr-4">{l.partner_name} <span className="text-slate-500">({l.partner_code})</span></td>
                <td className="pr-4 text-right">{l.depth}</td>
                <td className="pr-4 text-right">{l.bookings}</td>
                <td className="pr-4 text-right">{l.passengers}</td>
                <td className="pr-4 text-right">{money(l.net_sales, l.currency)}</td>
                <td className="text-right">{money(l.my_markup, l.currency)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
