import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { inputClass } from "@/components/action-form";
import { CsvLink, GroupPicker, RangeForm, ReportTable } from "@/components/finance-ui";
import { money } from "@/lib/format";
import { SavedReports } from "@/components/saved-reports";
import { Loading, one, type Query } from "../desk/ui";

const GROUPS = [["channel", "Channel"], ["partner", "Partner"], ["provider", "Supplier"], ["product", "Product"], ["day", "Day"], ["month", "Month"]] as [string, string][];
const CHANNELS = ["b2c", "b2b", "white_label", "api"] as const;
type Group = "channel" | "partner" | "provider" | "product" | "day" | "month";
type Channel = (typeof CHANNELS)[number];

export default function ReportsPage({ searchParams }: PageProps<"/reports">) {
  return (
    <div className="flex flex-col gap-8">
      <header>
        <h1 className="text-2xl font-semibold">Reports</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Sales are bookings ticketed in the period, from each booking&apos;s price snapshot. Platform margin is markup plus
          fees, less discounts and partner commission. Supplier figures count bookings created in the period.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Reports searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function Reports({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const group = (GROUPS.some(([g]) => g === one(q, "group_by")) ? one(q, "group_by") : "channel") as Group;
  const channel = (CHANNELS as readonly string[]).includes(one(q, "channel") ?? "") ? (one(q, "channel") as Channel) : null;
  const range = { from: one(q, "from") ?? null, to: one(q, "to") ?? null };
  const tenant = one(q, "tenant_id") ?? null;
  const api = await serverApi();
  const [{ data: sales, error }, { data: suppliers }, { data: brands }] = await Promise.all([
    api.GET("/v1/admin/finance/reports/sales", { params: { query: { group_by: group, channel, tenant_id: tenant, ...range } } }),
    api.GET("/v1/admin/finance/reports/suppliers", { params: { query: range } }),
    api.GET("/v1/admin/tenants"),
  ]);
  if (!sales) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  return (
    <>
      <RangeForm from={range.from ?? undefined} to={range.to ?? undefined}>
        <GroupPicker value={group} options={GROUPS} />
        <label className="flex flex-col gap-1"><span className="text-slate-600">Channel</span>
          <select name="channel" defaultValue={channel ?? ""} className={inputClass}>
            <option value="">All</option>
            {CHANNELS.map((c) => <option key={c} value={c}>{c}</option>)}
          </select></label>
        {brands && (
          <label className="flex flex-col gap-1"><span className="text-slate-600">Brand</span>
            <select name="tenant_id" defaultValue={tenant ?? ""} className={inputClass}>
              <option value="">All</option>
              {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </select></label>
        )}
      </RangeForm>
      <section className="flex flex-col gap-2">
        <div className="flex items-baseline gap-4">
          <h2 className="font-semibold">Sales by {GROUPS.find(([g]) => g === group)?.[1].toLowerCase()}</h2>
          <CsvLink path="/v1/admin/finance/reports/sales" query={{ group_by: group, channel, tenant_id: tenant, ...range }} />
        </div>
        <ReportTable rows={sales} columns={[["sales", "Sales"], ["supplier_cost", "Supplier cost"], ["markup", "Markup"], ["fees", "Fees"],
          ["discount", "Discounts"], ["commission", "Commission"], ["reseller_markup", "Reseller markup"], ["agency_markup", "Agency markup"],
          ["refunded", "Refunded"], ["platform_margin", "Platform margin"]]} />
      </section>
      <section className="flex flex-col gap-2">
        <div className="flex items-baseline gap-4">
          <h2 className="font-semibold">Suppliers</h2>
          <CsvLink path="/v1/admin/finance/reports/suppliers" query={range} />
        </div>
        {(suppliers ?? []).length === 0 ? <p className="text-sm text-slate-500">Nothing in this period.</p> : (
          <table className="text-sm">
            <thead>
              <tr className="text-left text-slate-500">
                <th className="pr-4">Supplier</th><th className="pr-4 text-right">Bookings</th><th className="pr-4 text-right">Ticketed</th>
                <th className="pr-4 text-right">Failed</th><th className="pr-4 text-right">Cancelled</th><th className="pr-4 text-right">Expired</th>
                <th className="pr-4 text-right">Success rate</th><th className="pr-4 text-right">Cost</th><th className="text-right">Refunded</th>
              </tr>
            </thead>
            <tbody>
              {(suppliers ?? []).map((s) => (
                <tr key={`${s.provider_code}-${s.currency}`} className="border-t">
                  <td className="py-1.5 pr-4 font-mono">{s.provider_code}</td>
                  <td className="pr-4 text-right">{s.bookings}</td>
                  <td className="pr-4 text-right">{s.ticketed}</td>
                  <td className={`pr-4 text-right ${s.supplier_failed ? "text-red-700" : ""}`}>{s.supplier_failed}</td>
                  <td className="pr-4 text-right">{s.cancelled}</td>
                  <td className="pr-4 text-right">{s.expired}</td>
                  <td className="pr-4 text-right">{s.success_rate == null ? "—" : `${Number(s.success_rate).toFixed(1)} %`}</td>
                  <td className="pr-4 text-right">{money(s.supplier_cost, s.currency)}</td>
                  <td className="text-right">{money(s.refunded, s.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <SavedReports kind="sales" page="/reports" params={{ group_by: group, channel, tenant_id: tenant }} />
    </>
  );
}
