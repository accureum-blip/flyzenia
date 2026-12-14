import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { BalanceTable, PayoutTable } from "@/components/earnings-ui";
import { CsvLink, RangeForm } from "@/components/finance-ui";
import { PayoutForm } from "@/components/payout-form";
import { money, when } from "@/lib/format";
import { permissionCodes, requireMe } from "@/lib/session";
import { Loading, one, type Query } from "../../desk/ui";
import { BrandHeader, brandContext, Refused } from "../ui";

export default function BrandEarningsPage({ searchParams }: PageProps<"/brand/earnings">) {
  return <Suspense fallback={<Loading />}><Earnings searchParams={searchParams} /></Suspense>;
}

async function Earnings({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const { tenantId, suffix } = await brandContext(q);
  const range = { from: one(q, "from"), to: one(q, "to") };
  const api = await serverApi();
  const path = { tenant_id: tenantId };
  const [me, { data: b, error }, { data: st, error: serr }, { data: payouts }] = await Promise.all([
    requireMe(),
    api.GET("/v1/tenants/{tenant_id}", { params: { path } }),
    api.GET("/v1/tenants/{tenant_id}/earnings", { params: { path, query: range } }),
    api.GET("/v1/tenants/{tenant_id}/payouts", { params: { path } }),
  ]);
  if (!b) return <Refused error={error} />;
  // Platform finance records payouts from here (staff view); the agency only reads.
  const canPay = !!suffix && permissionCodes(me).includes("invoices.manage");
  return (
    <div className="flex flex-col gap-6 text-sm">
      <BrandHeader brand={b} suffix={suffix} active="/brand/earnings" />
      <p className="max-w-3xl text-slate-600">
        Customers pay the platform. You earn the markup and service fee your own pricing rules add to each ticketed booking;
        a refund takes back the same share. Payouts send what you have earned, less any open subscription bills.
      </p>
      {!st ? <Refused error={serr} /> : (
        <>
          <section className="flex flex-col gap-2">
            <h2 className="font-semibold">Owed to you now</h2>
            <BalanceTable rows={st.balances} action={canPay ? (x) => <PayoutForm tenantId={tenantId} currency={x.currency} /> : undefined} />
          </section>
          <section className="flex flex-col gap-3">
            <div className="flex flex-wrap items-end gap-4">
              <h2 className="font-semibold">Statement {st.period_from} to {st.period_to}</h2>
              <RangeForm from={st.period_from} to={st.period_to}>{suffix && <input type="hidden" name="tenant" value={tenantId} />}</RangeForm>
              <CsvLink path={`/v1/tenants/${tenantId}/earnings`} query={range} />
            </div>
            {st.period.length === 0 ? <p className="text-slate-500">Nothing in this period.</p> : (
              <table>
                <thead><tr className="text-left text-slate-500"><th className="pr-4">Currency</th><th className="pr-4 text-right">Bookings</th><th className="pr-4 text-right">Earned</th><th className="pr-4 text-right">Refunded</th><th className="pr-4 text-right">Net</th><th className="pr-4 text-right">Bills issued</th><th className="text-right">Paid out</th></tr></thead>
                <tbody>
                  {st.period.map((p) => (
                    <tr key={p.currency} className="border-t">
                      <td className="py-1.5 pr-4">{p.currency}</td>
                      <td className="pr-4 text-right">{p.bookings}</td>
                      <td className="pr-4 text-right">{money(p.earned, p.currency)}</td>
                      <td className="pr-4 text-right">{money(p.reversed, p.currency)}</td>
                      <td className="pr-4 text-right font-medium">{money(p.net, p.currency)}</td>
                      <td className="pr-4 text-right">{money(p.bills, p.currency)}</td>
                      <td className="text-right">{money(p.paid_out, p.currency)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {st.lines.length > 0 && (
              <table>
                <thead><tr className="text-left text-slate-500"><th className="pr-4">Date</th><th className="pr-4">Booking</th><th className="pr-4">Line</th><th className="pr-4 text-right">Markup</th><th className="pr-4 text-right">Service fee</th><th className="pr-4 text-right">Amount</th><th>Payout</th></tr></thead>
                <tbody>
                  {st.lines.map((l) => (
                    <tr key={l.id} className="border-t">
                      <td className="py-1.5 pr-4">{when(l.created_at)}</td>
                      <td className="pr-4 font-mono">{l.booking_reference}</td>
                      <td className="pr-4">{l.kind === "earning" ? "Ticketed" : `Refund (${Math.round(Number(l.refund_share) * 100)} %)`}</td>
                      <td className="pr-4 text-right">{money(l.markup_amount, l.currency)}</td>
                      <td className="pr-4 text-right">{money(l.fees_amount, l.currency)}</td>
                      <td className="pr-4 text-right font-medium">{money(l.amount, l.currency)}</td>
                      <td className="font-mono text-xs">{l.payout_number ?? "unpaid"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </>
      )}
      <section className="flex flex-col gap-2">
        <div className="flex items-baseline gap-4">
          <h2 className="font-semibold">Payouts</h2>
          <CsvLink path={`/v1/tenants/${tenantId}/payouts`} />
        </div>
        <PayoutTable rows={payouts ?? []} />
      </section>
    </div>
  );
}
