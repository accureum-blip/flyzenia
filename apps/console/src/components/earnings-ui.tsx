import type { Schemas } from "@flyzenia/web-core/server";
import type { ReactNode } from "react";
import { money, when } from "@/lib/format";

/** What white-label agencies are owed now, per currency. `action` renders per-row controls (staff: record payout). */
export function BalanceTable({ rows, showBrand = false, action }: {
  rows: Schemas["AgencyBalance"][]; showBrand?: boolean; action?: (b: Schemas["AgencyBalance"]) => ReactNode;
}) {
  if (rows.length === 0) return <p className="text-sm text-slate-500">Nothing is owed right now.</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          {showBrand && <th className="pr-4">Agency</th>}<th className="pr-4">Currency</th><th className="pr-4 text-right">Earned, not paid</th>
          <th className="pr-4 text-right">Open bills</th><th className="pr-4 text-right">Next payout</th><th className="pr-4 text-right">Lines</th>{action && <th></th>}
        </tr>
      </thead>
      <tbody>
        {rows.map((b) => (
          <tr key={`${b.tenant_id}-${b.currency}`} className="border-t align-top">
            {showBrand && <td className="py-1.5 pr-4">{b.tenant_name}</td>}
            <td className="py-1.5 pr-4">{b.currency}</td>
            <td className="pr-4 text-right">{money(b.owed, b.currency)}</td>
            <td className="pr-4 text-right">{money(b.open_bills, b.currency)}</td>
            <td className="pr-4 text-right font-medium">{money(b.net_payable, b.currency)}</td>
            <td className="pr-4 text-right">{b.unpaid_lines}</td>
            {action && <td className="py-1">{action(b)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function PayoutTable({ rows, showBrand = false }: { rows: Schemas["AgencyPayoutOut"][]; showBrand?: boolean }) {
  if (rows.length === 0) return <p className="text-sm text-slate-500">No payouts yet.</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-4">Payout</th>{showBrand && <th className="pr-4">Agency</th>}<th className="pr-4">Date</th>
          <th className="pr-4 text-right">Earnings</th><th className="pr-4 text-right">Bills deducted</th><th className="pr-4 text-right">Sent</th>
          <th className="pr-4">Bank reference</th><th className="pr-4">Bills</th><th>By</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((p) => (
          <tr key={p.id} className="border-t align-top">
            <td className="py-1.5 pr-4 font-mono">{p.payout_number}</td>
            {showBrand && <td className="pr-4">{p.tenant_name}</td>}
            <td className="pr-4">{when(p.created_at)}</td>
            <td className="pr-4 text-right">{money(p.earnings_amount, p.currency)}</td>
            <td className="pr-4 text-right">{money(p.bills_offset, p.currency)}</td>
            <td className="pr-4 text-right font-medium">{money(p.amount, p.currency)}</td>
            <td className="pr-4" title={p.note ?? undefined}>{p.reference}</td>
            <td className="pr-4 font-mono text-xs">{p.bill_numbers.join(", ") || "—"}</td>
            <td>{p.created_by_name ?? "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
