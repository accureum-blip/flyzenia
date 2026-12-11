import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { BillTable } from "@/components/billing-ui";
import { CsvLink } from "@/components/finance-ui";
import { money } from "@/lib/format";
import { Loading, type Query } from "../../desk/ui";
import { BrandHeader, brandContext, Refused } from "../ui";

export default function BrandBillingPage({ searchParams }: PageProps<"/brand/billing">) {
  return <Suspense fallback={<Loading />}><Billing searchParams={searchParams} /></Suspense>;
}

async function Billing({ searchParams }: { searchParams: Promise<Query> }) {
  const { tenantId, suffix } = await brandContext(await searchParams);
  const api = await serverApi();
  const path = { tenant_id: tenantId };
  const [{ data: b, error }, { data: subs }, { data: bills, error: berr }] = await Promise.all([
    api.GET("/v1/tenants/{tenant_id}", { params: { path } }),
    api.GET("/v1/tenants/{tenant_id}/subscription", { params: { path } }),
    api.GET("/v1/tenants/{tenant_id}/bills", { params: { path } }),
  ]);
  if (!b) return <Refused error={error} />;
  return (
    <div className="flex flex-col gap-6 text-sm">
      <BrandHeader brand={b} suffix={suffix} active="/brand/billing" />
      <section>
        <h2 className="mb-2 font-semibold">Subscription</h2>
        {(subs ?? []).length === 0 ? <p className="text-slate-500">No subscription.</p> : (
          <table>
            <thead><tr className="text-left text-slate-500"><th className="pr-4">Plan</th><th className="pr-4">Monthly</th><th className="pr-4">Included</th><th className="pr-4">Per booking</th><th className="pr-4">Of sales</th><th className="pr-4">From</th><th className="pr-4">Trial to</th><th>Until</th></tr></thead>
            <tbody>
              {(subs ?? []).map((s) => (
                <tr key={s.id} className={`border-t ${s.ends_on ? "text-slate-400" : ""}`}>
                  <td className="py-1.5 pr-4 font-medium">{s.plan_name}</td>
                  <td className="pr-4">{money(s.monthly_fee, s.currency)}</td>
                  <td className="pr-4">{s.included_bookings}</td>
                  <td className="pr-4">{money(s.booking_fee, s.currency)}</td>
                  <td className="pr-4">{Number(s.sales_percent)} %</td>
                  <td className="pr-4">{s.starts_on}</td>
                  <td className="pr-4">{s.trial_ends_on ?? "—"}</td>
                  <td>{s.ends_on ?? "current"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <section className="flex flex-col gap-2">
        <div className="flex items-baseline gap-4"><h2 className="font-semibold">Bills</h2><CsvLink path={`/v1/tenants/${tenantId}/bills`} /></div>
        <p className="text-slate-600">Issued on the 1st of each month for the month before. Pay by bank transfer quoting the bill number.</p>
        {bills ? <BillTable rows={bills} /> : <Refused error={berr} />}
      </section>
    </div>
  );
}
