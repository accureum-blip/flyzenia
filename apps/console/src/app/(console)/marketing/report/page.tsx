import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { inputClass } from "@/components/action-form";
import { CsvLink, RangeForm } from "@/components/finance-ui";
import { money, when } from "@/lib/format";
import { Loading } from "../../desk/ui";

type Query = Record<string, string | string[] | undefined>;
type Group = "channel" | "campaign" | "tenant" | "day";
const GROUPS: Group[] = ["channel", "campaign", "tenant", "day"];

function one(q: Query, k: string): string | undefined {
  const v = q[k];
  return (Array.isArray(v) ? v[0] : v) || undefined;
}

export default function MarketingReportPage({ searchParams }: PageProps<"/marketing/report">) {
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">Marketing report</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Clicks on deeplinks and campaign links, bookings credited to the last click inside the attribution window,
          conversions (ticketed) with their cost, and cancellations. Amounts are in one currency; bookings in other
          currencies are converted at the latest exchange rate. Conversion costs are accrued to the ledger daily
          (marketing expense / marketing payable).
        </p>
      </header>
      <Suspense fallback={<Loading />}><Report searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function Report({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const groupBy = (GROUPS as string[]).includes(one(q, "group_by") ?? "") ? (one(q, "group_by") as Group) : "channel";
  const query = { group_by: groupBy, from: one(q, "from"), to: one(q, "to"), currency: one(q, "currency")?.toUpperCase(),
                  channel_id: one(q, "channel_id") };
  const api = await serverApi();
  const [{ data, error }, { data: events }] = await Promise.all([
    api.GET("/v1/admin/marketing/report", { params: { query } }),
    api.GET("/v1/admin/marketing/events", { params: { query: { from: query.from, to: query.to, channel_id: query.channel_id } } }),
  ]);
  if (!data) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const currency = data[0]?.currency ?? query.currency ?? "";
  return (
    <>
      <RangeForm from={query.from} to={query.to}>
        <label className="flex flex-col gap-1"><span className="text-slate-600">Group by</span>
          <select name="group_by" defaultValue={groupBy} className={inputClass}>
            {GROUPS.map((g) => <option key={g} value={g}>{g === "tenant" ? "brand" : g}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1"><span className="text-slate-600">Currency</span>
          <input name="currency" defaultValue={query.currency} placeholder="default" pattern="[A-Za-z]{3}" className={`${inputClass} w-24 uppercase`} />
        </label>
        {query.channel_id && <input type="hidden" name="channel_id" value={query.channel_id} />}
      </RangeForm>
      {data.length === 0 ? <p className="text-sm text-slate-500">No marketing activity in this period.</p> : (
        <table className="text-sm">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="pr-4">{groupBy === "tenant" ? "Brand" : groupBy[0].toUpperCase() + groupBy.slice(1)}</th>
              <th className="pr-4 text-right">Clicks</th><th className="pr-4 text-right">Bookings</th>
              <th className="pr-4 text-right">Conv. rate</th><th className="pr-4 text-right">Ticketed</th>
              <th className="pr-4 text-right">Cancelled</th><th className="pr-4 text-right">Booked</th>
              <th className="pr-4 text-right">Ticketed value</th><th className="pr-4 text-right">Cost</th>
            </tr>
          </thead>
          <tbody>
            {data.map((r) => (
              <tr key={r.key} className="border-t">
                <td className="py-1.5 pr-4">{r.label}</td>
                <td className="pr-4 text-right">{r.clicks}</td><td className="pr-4 text-right">{r.bookings}</td>
                <td className="pr-4 text-right">{r.conversion_rate === null ? "—" : `${(r.conversion_rate * 100).toFixed(1)}%`}</td>
                <td className="pr-4 text-right">{r.conversions}</td><td className="pr-4 text-right">{r.cancellations}</td>
                <td className="pr-4 text-right">{money(r.booked_amount, currency)}</td>
                <td className="pr-4 text-right">{money(r.converted_amount, currency)}</td>
                <td className="pr-4 text-right">{money(r.cost, currency)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="flex gap-4">
        <CsvLink path="/v1/admin/marketing/report" query={query} />
        <CsvLink path="/v1/admin/marketing/events" query={{ from: query.from, to: query.to, channel_id: query.channel_id }}>Download events CSV</CsvLink>
      </div>
      {events && events.length > 0 && (
        <section>
          <h2 className="mb-2 font-semibold">Recent events</h2>
          <table className="text-sm">
            <thead><tr className="text-left text-slate-500"><th className="pr-4">When</th><th className="pr-4">Event</th><th className="pr-4">Channel</th><th className="pr-4">Campaign</th><th className="pr-4">Brand</th><th className="pr-4">Booking</th><th className="pr-4 text-right">Amount</th><th className="pr-4 text-right">Cost</th></tr></thead>
            <tbody>
              {events.slice(0, 50).map((e) => (
                <tr key={e.id} className="border-t">
                  <td className="py-1 pr-4 text-slate-500">{when(e.occurred_at)}</td><td className="pr-4">{e.event_type}</td>
                  <td className="pr-4">{e.channel_code}</td><td className="pr-4">{e.campaign_code ?? "—"}</td>
                  <td className="pr-4">{e.tenant_code}</td><td className="pr-4 font-mono">{e.booking_reference ?? e.landing_path ?? ""}</td>
                  <td className="pr-4 text-right">{e.amount && e.currency ? money(e.amount, e.currency) : ""}</td>
                  <td className="pr-4 text-right">{e.cost && e.currency ? money(e.cost, e.currency) : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </>
  );
}
