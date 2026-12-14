import type { Schemas } from "@flyzenia/web-core/server";
import type { ReactNode } from "react";
import { money } from "@/lib/format";
import { crmHref } from "@/lib/paths";

/** White-label subscription bills. `action` renders per-row controls (staff: record payment). */
export function BillTable({ rows, showBrand = false, action }: {
  rows: Schemas["BillOut"][]; showBrand?: boolean; action?: (b: Schemas["BillOut"]) => ReactNode;
}) {
  if (rows.length === 0) return <p className="text-sm text-slate-500">No bills yet.</p>;
  const tone = (s: string) => s === "paid" ? "text-green-700" : s === "overdue" ? "text-red-700" : "";
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-4">Bill</th>{showBrand && <th className="pr-4">Brand</th>}<th className="pr-4">Month</th><th className="pr-4">Due</th>
          <th className="pr-4 text-right">Subscription</th><th className="pr-4 text-right">Bookings</th><th className="pr-4 text-right">Booking fees</th>
          <th className="pr-4 text-right">Sales fees</th><th className="pr-4 text-right">Total</th><th className="pr-4">Status</th><th className="pr-4"></th>{action && <th></th>}
        </tr>
      </thead>
      <tbody>
        {rows.map((b) => (
          <tr key={b.id} className="border-t align-top">
            <td className="py-1.5 pr-4 font-mono">{b.bill_number}</td>
            {showBrand && <td className="pr-4">{b.tenant_name}</td>}
            <td className="pr-4">{b.period_from.slice(0, 7)}</td>
            <td className="pr-4">{b.due_date}</td>
            <td className="pr-4 text-right">{money(b.subscription_fee, b.currency)}</td>
            <td className="pr-4 text-right">{b.billable_bookings} / {b.bookings}</td>
            <td className="pr-4 text-right">{money(b.booking_fees, b.currency)}</td>
            <td className="pr-4 text-right" title={`on ${money(b.sales_volume, b.currency)} of sales`}>{money(b.sales_fees, b.currency)}</td>
            <td className="pr-4 text-right font-medium">{money(b.total, b.currency)}</td>
            <td className={`pr-4 ${tone(b.status)}`}>{b.status}{b.paid_reference && <span className="text-slate-500"> · {b.paid_reference}</span>}</td>
            <td className="pr-4"><a className="text-blue-700 underline" href={crmHref(`/export/v1/tenants/${b.tenant_id}/bills/${b.id}/pdf`)}>PDF</a></td>
            {action && <td>{action(b)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
