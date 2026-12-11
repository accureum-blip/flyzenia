import type { Schemas } from "@flyzenia/web-core/server";
import Link from "next/link";
import { money, StatusBadge, when } from "@/lib/format";

export const CABINS: [string, string][] = [
  ["economy", "Economy"], ["premium_economy", "Premium economy"], ["business", "Business"], ["first", "First"],
];
export const cabinLabel = (c: string | null | undefined) => (c ? CABINS.find(([k]) => k === c)?.[1] ?? c : "—");

export function ApprovalBadge({ status }: { status: string | null | undefined }) {
  if (!status) return null;
  const tone = status === "approved" || status === "not_required" ? "bg-green-100 text-green-800"
    : status === "pending" ? "bg-sky-100 text-sky-800"
    : status === "rejected" ? "bg-red-100 text-red-800" : "bg-gray-200 text-gray-700";
  const label = status === "not_required" ? "no approval needed" : status;
  return <span className={`rounded-lg px-2 py-0.5 text-xs font-medium ${tone}`}>{label}</span>;
}

export function Violations({ items }: { items: { code: string; message: string }[] }) {
  if (!items.length) return <span className="text-green-700">Within policy</span>;
  return (
    <ul className="list-disc pl-5 text-amber-800">
      {items.map((v) => <li key={v.code + v.message}>{v.message}</li>)}
    </ul>
  );
}

/** Corporate pages answer 403 not_corporate for agency users and staff. */
export function NotCorporate({ error }: { error: unknown }) {
  const p = (error ?? {}) as { detail?: string };
  return <p className="text-sm text-red-600">{p.detail ?? "Corporate travel is not available to you."}</p>;
}

export function ApprovalTable({ rows, showTraveller = true }: { rows: Schemas["ApprovalSummary"][]; showTraveller?: boolean }) {
  if (!rows.length) return <p className="text-sm text-slate-500">Nothing here.</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-4">Trip</th><th className="pr-4">Approval</th><th className="pr-4">Booking</th>
          {showTraveller && <th className="pr-4">Traveller</th>}
          <th className="pr-4">Route</th><th className="pr-4">Departs</th><th className="pr-4">Policy</th>
          <th className="pr-4 text-right">Total</th><th>Respond by</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((a) => (
          <tr key={a.id} className="border-t align-top">
            <td className="py-1.5 pr-4 font-mono"><Link href={`/corporate/trips/${a.booking_id}`} className="font-medium text-indigo-600 hover:underline">{a.booking_reference}</Link></td>
            <td className="pr-4"><ApprovalBadge status={a.status} />{a.can_decide && <span className="ml-1 text-xs font-medium text-indigo-600">your call</span>}</td>
            <td className="pr-4"><StatusBadge status={a.booking_status} /></td>
            {showTraveller && <td className="pr-4">{a.employee_name}{a.department_name ? ` · ${a.department_name}` : ""}</td>}
            <td className="pr-4">{a.route}</td>
            <td className="pr-4">{when(a.departure_at)}</td>
            <td className="pr-4">{a.in_policy ? "in policy" : <span className="text-amber-800">{a.violations.length} exception{a.violations.length === 1 ? "" : "s"}</span>}</td>
            <td className="pr-4 text-right">{money(a.total_amount, a.currency)}</td>
            <td className="text-slate-500">{a.status === "pending" ? when(a.expires_at) : "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
