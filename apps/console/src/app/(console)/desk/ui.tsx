import type { Schemas } from "@flyzenia/web-core/server";
import Link from "next/link";
import type { ReactNode } from "react";
import { money, QuoteBadge, StatusBadge, when } from "@/lib/format";

export type Query = Record<string, string | string[] | undefined>;
export const one = (q: Query, k: string) => (Array.isArray(q[k]) ? q[k]?.[0] : (q[k] as string | undefined)) || undefined;

export function Loading() {
  return <p className="text-sm text-slate-400">Loading…</p>;
}

export function Row({ label, children }: { label: string; children: ReactNode }) {
  return (<><dt className="text-slate-500">{label}</dt><dd>{children}</dd></>);
}

export function BookingTable({ rows, showAgent = true }: { rows: Schemas["PartnerBookingSummary"][]; showAgent?: boolean }) {
  if (!rows.length) return <p className="text-sm text-slate-500">No bookings.</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-4">Reference</th><th className="pr-4">Status</th><th className="pr-4">Customer</th>
          <th className="pr-4">Route</th><th className="pr-4">Departs</th><th className="pr-4">Lead passenger</th>
          {showAgent && <th className="pr-4">Booked by</th>}
          <th className="pr-4 text-right">Total</th><th>Created</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((b) => (
          <tr key={b.id} className="border-t">
            <td className="py-1.5 pr-4 font-mono"><Link href={`/desk/bookings/${b.id}`} className="font-medium text-indigo-600 hover:underline">{b.reference}</Link></td>
            <td className="pr-4"><StatusBadge status={b.status} /></td>
            <td className="pr-4">{b.customer_name}</td>
            <td className="pr-4">{b.origin}→{b.destination}</td>
            <td className="pr-4">{when(b.departure_at)}</td>
            <td className="pr-4">{b.lead_passenger}</td>
            {showAgent && <td className="pr-4">{b.agent_name}{b.team_name ? ` · ${b.team_name}` : b.branch_name ? ` · ${b.branch_name}` : ""}</td>}
            <td className="pr-4 text-right">{money(b.total_amount, b.currency)}</td>
            <td className="text-slate-500">{when(b.created_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function QuoteTable({ rows }: { rows: Schemas["QuoteSummary"][] }) {
  if (!rows.length) return <p className="text-sm text-slate-500">No quotes.</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-4">Reference</th><th className="pr-4">Status</th><th className="pr-4">Customer</th>
          <th className="pr-4">Route</th><th className="pr-4">Departs</th><th className="pr-4">Created by</th>
          <th className="pr-4 text-right">Total</th><th>Valid until</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((q) => (
          <tr key={q.id} className="border-t">
            <td className="py-1.5 pr-4 font-mono"><Link href={`/desk/quotes/${q.id}`} className="font-medium text-indigo-600 hover:underline">{q.reference}</Link></td>
            <td className="pr-4"><QuoteBadge status={q.status} /></td>
            <td className="pr-4">{q.customer_name}</td>
            <td className="pr-4">{q.route}</td>
            <td className="pr-4">{when(q.departure_at)}</td>
            <td className="pr-4">{q.created_by_name}</td>
            <td className="pr-4 text-right">{money(q.total_amount, q.currency)}</td>
            <td className="text-slate-500">{when(q.valid_until)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Shown when the API refuses the desk: not a partner user, partner suspended, or MFA required. */
export function DeskRefused({ error }: { error: unknown }) {
  const p = (error ?? {}) as { code?: string; detail?: string };
  if (p.code === "mfa_required") {
    return (
      <p className="text-sm">Your company requires two-factor authentication.{" "}
        <Link href="/account/security" className="font-medium text-indigo-600 hover:underline">Set it up or verify now</Link>.</p>
    );
  }
  return <p className="text-sm text-red-600">{p.detail ?? "The agent desk is not available to you."}</p>;
}
