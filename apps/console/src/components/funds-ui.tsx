import type { Schemas } from "@flyzenia/web-core/server";
import Link from "next/link";
import type { ReactNode } from "react";
import { money, when } from "@/lib/format";

type Summary = Schemas["FundsSummary"];

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="min-w-56 rounded-lg border p-4">
      <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</div>
      {children}
    </div>
  );
}

function Line({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className="flex justify-between gap-6 text-sm">
      <span className="text-slate-600">{label}</span>
      <span className={strong ? "font-semibold" : ""}>{value}</span>
    </div>
  );
}

/** Wallet, credit and earnings owed, side by side. */
export function FundsCards({ s }: { s: Summary }) {
  const c = s.currency;
  return (
    <div className="flex flex-wrap gap-4">
      {s.wallet && (
        <Card title="Wallet">
          <Line label="Available" value={money(s.wallet.available, c)} strong />
          <Line label="Held for bookings" value={money(s.wallet.held, c)} />
          <Line label="Balance" value={money(s.wallet.balance, c)} />
        </Card>
      )}
      {s.credit ? (
        <Card title={`Credit${s.credit.status === "frozen" ? " (on hold)" : s.credit.paused_for_overdue ? " (paused: invoice overdue)" : ""}`}>
          <Line label="Available" value={money(s.credit.available, c)} strong />
          <Line label="Limit" value={money(s.credit.credit_limit, c)} />
          <Line label="Used (to settle)" value={money(s.credit.used, c)} />
          <Line label="Held for bookings" value={money(s.credit.held, c)} />
          <Line label="Terms" value={`${s.credit.payment_terms_days} days`} />
          {s.credit.oldest_overdue_days != null && s.credit.oldest_overdue_days > 0 && (
            <p className={`mt-1 max-w-56 text-xs ${s.credit.paused_for_overdue ? "font-medium text-red-700" : "text-amber-700"}`}>
              Oldest invoice {s.credit.oldest_overdue_days} days overdue.
              {s.credit.paused_for_overdue ? " New bookings on credit are paused until it is paid." : s.credit.overdue_grace_days != null ? ` Credit pauses after ${s.credit.overdue_grace_days} days.` : ""}
            </p>
          )}
        </Card>
      ) : (
        <Card title="Credit"><p className="text-sm text-slate-500">No credit facility.</p></Card>
      )}
      {s.earnings_payable != null && (
        <Card title="Earnings owed">
          <Line label="Commission & markup" value={money(s.earnings_payable, c)} strong />
          <p className="mt-1 max-w-56 text-xs text-slate-500">Paid into the wallet by our finance team.</p>
        </Card>
      )}
      <Card title="Payment methods">
        <p className="text-sm">{s.payment_methods.map((m) => METHOD_LABEL[m] ?? m).join(", ")}</p>
      </Card>
    </div>
  );
}

export const METHOD_LABEL: Record<string, string> = {
  customer_payment: "Customer card",
  card: "Customer card",
  wallet: "Wallet",
  credit: "Credit account",
};

const EARNING_KIND: Record<string, string> = {
  commission: "Commission",
  agency_markup: "Your markup (card sale)",
  reseller_markup: "Reseller markup (downstream sale)",
};

const KIND_LABEL: Record<string, string> = {
  top_up: "Top-up",
  hold: "Hold",
  capture: "Charged",
  release: "Hold released",
  refund: "Refund",
  adjustment: "Adjustment",
  settlement: "Settlement",
  earnings_payout: "Earnings paid",
};

export function TransactionsTable({ rows, bookingHref }: { rows: Schemas["FundsTransactionOut"][]; bookingHref?: (id: string) => string }) {
  if (!rows.length) return <p className="text-sm text-slate-500">No movements yet.</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-4">When</th><th className="pr-4">Account</th><th className="pr-4">Movement</th>
          <th className="pr-4 text-right">Amount</th><th className="pr-4 text-right">Balance / used after</th>
          <th className="pr-4 text-right">Held after</th><th className="pr-4">Booking / reference</th><th>By</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((t) => (
          <tr key={t.id} className="border-t">
            <td className="py-1.5 pr-4 text-slate-500">{when(t.created_at)}</td>
            <td className="pr-4">{t.account}</td>
            <td className="pr-4">{KIND_LABEL[t.kind] ?? t.kind}{t.note ? <span className="text-slate-500"> · {t.note}</span> : null}</td>
            <td className="pr-4 text-right">{money(t.amount, t.currency)}</td>
            <td className="pr-4 text-right">{money(t.balance_after, t.currency)}</td>
            <td className="pr-4 text-right">{money(t.held_after, t.currency)}</td>
            <td className="pr-4 font-mono">
              {t.booking_id && t.booking_reference && bookingHref
                ? <Link href={bookingHref(t.booking_id)} className="font-medium text-indigo-600 hover:underline">{t.booking_reference}</Link>
                : t.booking_reference ?? t.reference ?? "—"}
            </td>
            <td className="text-slate-500">{t.created_by_name ?? "system"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function EarningsStatement({ s, bookingHref }: { s: Schemas["EarningsStatement"]; bookingHref?: (id: string) => string }) {
  const c = s.currency;
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap gap-6 text-sm">
        <span>Owed now <strong>{money(s.payable, c)}</strong></span>
        <span>Commission earned {money(s.commission_earned, c)}</span>
        <span>Markup earned {money(s.markup_earned, c)}</span>
        {Number(s.reseller_markup_earned) > 0 && <span>Reseller markup {money(s.reseller_markup_earned, c)}</span>}
        <span>Paid out {money(s.paid_out, c)}</span>
        <span>Reversed {money(s.reversed, c)}</span>
      </div>
      {s.items.length === 0 ? <p className="text-sm text-slate-500">Nothing earned yet.</p> : (
        <table className="text-sm">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="pr-4">Booking</th><th className="pr-4">Kind</th><th className="pr-4 text-right">Amount</th>
              <th className="pr-4">Status</th><th className="pr-4">Earned</th><th>Paid / reversed</th>
            </tr>
          </thead>
          <tbody>
            {s.items.map((e) => (
              <tr key={e.id} className="border-t">
                <td className="py-1.5 pr-4 font-mono">
                  {bookingHref && e.kind !== "reseller_markup"
                    ? <Link href={bookingHref(e.booking_id)} className="font-medium text-indigo-600 hover:underline">{e.booking_reference}</Link>
                    : e.kind === "reseller_markup"
                      ? <Link href={`/reseller/bookings?reference=${e.booking_reference}`} className="font-medium text-indigo-600 hover:underline">{e.booking_reference}</Link>
                      : e.booking_reference}
                </td>
                <td className="pr-4">{EARNING_KIND[e.kind] ?? e.kind}</td>
                <td className="pr-4 text-right">{money(e.amount, e.currency)}</td>
                <td className="pr-4">{e.status}</td>
                <td className="pr-4 text-slate-500">{when(e.earned_at)}</td>
                <td className="text-slate-500">{e.reversed_at
                  ? `${e.reversed_amount != null && Number(e.reversed_amount) < Number(e.amount) ? `${money(e.reversed_amount, e.currency)} ` : ""}reversed ${when(e.reversed_at)}`
                  : when(e.paid_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

const RULE_KIND: Record<string, string> = {
  markup: "Platform markup",
  service_fee: "Service fee",
  negotiated_discount: "Negotiated discount",
  commission: "Commission",
  agency_markup: "Agency markup",
};

function ruleAmount(r: Schemas["RuleOut"]): string {
  const parts = [];
  if (Number(r.percent) > 0) parts.push(`${Number(r.percent)} %`);
  if (Number(r.fixed_amount) > 0) parts.push(`${money(r.fixed_amount, r.currency)}${r.per_passenger ? " per passenger" : ""}`);
  return parts.join(" + ");
}

/** Pricing rules; `end` renders a stop button for rules still in force. */
export function RulesTable({ rules, end }: { rules: Schemas["RuleOut"][]; end?: (r: Schemas["RuleOut"]) => ReactNode }) {
  if (!rules.length) return <p className="text-sm text-slate-500">No rules.</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-4">Name</th><th className="pr-4">Kind</th><th className="pr-4">Amount</th>
          <th className="pr-4">Only when</th><th className="pr-4">Priority</th><th className="pr-4">From</th>
          <th className="pr-4">Until</th><th className="pr-4">State</th><th />
        </tr>
      </thead>
      <tbody>
        {rules.map((r) => (
          <tr key={r.id} className={`border-t ${r.in_force ? "" : "text-slate-400"}`}>
            <td className="py-1.5 pr-4">{r.name}</td>
            <td className="pr-4">{RULE_KIND[r.kind] ?? r.kind}</td>
            <td className="pr-4">{ruleAmount(r)}</td>
            <td className="pr-4">{Object.entries(r.conditions).map(([k, v]) => `${k}=${v}`).join(", ") || "always"}</td>
            <td className="pr-4">{r.priority}</td>
            <td className="pr-4">{when(r.effective_from)}</td>
            <td className="pr-4">{when(r.effective_to)}</td>
            <td className="pr-4">{r.in_force ? "in force" : "ended"}</td>
            <td>{r.in_force && end ? end(r) : null}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
