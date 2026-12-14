import type { Schemas } from "@flyzenia/web-core/server";
import Link from "next/link";
import type { ReactNode } from "react";
import { inputClass } from "@/components/action-form";
import { money, when } from "@/lib/format";
import { crmHref } from "@/lib/paths";

type Invoice = Schemas["InvoiceSummary"];
type Query = Record<string, string | null | undefined>;

/** Link to download an API list as CSV through the console's /export route. */
export function CsvLink({ path, query = {}, children = "Download CSV" }: { path: string; query?: Query; children?: ReactNode }) {
  const q = new URLSearchParams(Object.entries(query).filter((e): e is [string, string] => !!e[1]));
  const s = q.toString();
  return (
    <a href={crmHref(`/export${path}${s ? `?${s}` : ""}`)} className="text-sm text-indigo-600 hover:underline" download>
      {children}
    </a>
  );
}

/** GET form with a date range (and any extra fields) that reloads the page with the query. */
export function RangeForm({ from, to, children }: { from?: string; to?: string; children?: ReactNode }) {
  return (
    <form className="flex flex-wrap items-end gap-2 text-sm">
      {children}
      <label className="flex flex-col gap-1"><span className="text-slate-600">From</span>
        <input name="from" type="date" defaultValue={from} className={inputClass} /></label>
      <label className="flex flex-col gap-1"><span className="text-slate-600">To</span>
        <input name="to" type="date" defaultValue={to} className={inputClass} /></label>
      <button className="rounded-lg border px-3 py-1.5">Show</button>
    </form>
  );
}

const STATUS_TONE: Record<string, string> = {
  paid: "bg-green-100 text-green-800",
  partially_paid: "bg-amber-100 text-amber-800",
  open: "bg-gray-100 text-gray-800",
  overdue: "bg-red-100 text-red-800",
  credit_note: "bg-blue-100 text-blue-800",
  credited: "bg-slate-200 text-slate-700",
};

export function InvoiceStatus({ i }: { i: Pick<Invoice, "status" | "days_overdue"> }) {
  const label = i.status === "overdue" ? `overdue ${i.days_overdue} d` : i.status.replace("_", " ");
  return <span className={`rounded-lg px-1.5 py-0.5 text-xs ${STATUS_TONE[i.status] ?? ""}`}>{label}</span>;
}

export function InvoiceTable({ rows, href, showPartner = false }: { rows: Invoice[]; href: (id: string) => string; showPartner?: boolean }) {
  if (rows.length === 0) return <p className="text-sm text-slate-500">No invoices.</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-4">Invoice</th>{showPartner && <th className="pr-4">Partner</th>}<th className="pr-4">Period</th>
          <th className="pr-4">Issued</th><th className="pr-4">Due</th><th className="pr-4 text-right">Total</th>
          <th className="pr-4 text-right">Paid</th><th className="pr-4 text-right">Outstanding</th><th>Status</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((i) => (
          <tr key={i.id} className="border-t">
            <td className="py-1.5 pr-4"><Link href={href(i.id)} className="font-mono text-indigo-600 hover:underline">{i.invoice_number}</Link></td>
            {showPartner && <td className="pr-4">{i.partner_name} <span className="text-slate-500">({i.partner_code})</span></td>}
            <td className="pr-4 text-slate-600">{i.period_from} – {i.period_to}</td>
            <td className="pr-4">{i.issue_date}</td>
            <td className="pr-4">{i.due_date}</td>
            <td className="pr-4 text-right">{money(i.total, i.currency)}</td>
            <td className="pr-4 text-right">{money(i.paid, i.currency)}</td>
            <td className="pr-4 text-right font-medium">{money(i.outstanding, i.currency)}</td>
            <td><InvoiceStatus i={i} /></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function InvoiceView({ inv, bookingHref, csvPath, children }: { inv: Schemas["InvoiceDetail"]; bookingHref: (id: string) => string; csvPath: string; children?: ReactNode }) {
  const addr = Object.values(inv.bill_to_address).filter(Boolean).join(", ");
  return (
    <div className="flex flex-col gap-6 text-sm">
      <header className="flex flex-wrap items-baseline gap-3">
        <h1 className="font-mono text-2xl font-semibold">{inv.invoice_number}</h1>
        <InvoiceStatus i={inv} />
        <a href={crmHref(`/export${csvPath}/pdf`)} className="text-sm text-indigo-600 hover:underline" download>Download PDF</a>
        <CsvLink path={csvPath}>Lines as CSV</CsvLink>
      </header>
      <div className="grid max-w-4xl grid-cols-2 gap-6">
        <dl className="grid grid-cols-[8rem_1fr] gap-y-1">
          <dt className="text-slate-500">Bill to</dt><dd className="font-medium">{inv.bill_to}</dd>
          <dt className="text-slate-500">Address</dt><dd>{addr || "—"}</dd>
          <dt className="text-slate-500">Account</dt><dd>{inv.partner_code}</dd>
        </dl>
        <dl className="grid grid-cols-[8rem_1fr] gap-y-1">
          <dt className="text-slate-500">Period</dt><dd>{inv.period_from} – {inv.period_to}</dd>
          <dt className="text-slate-500">Issued</dt><dd>{inv.issue_date}</dd>
          <dt className="text-slate-500">Due</dt><dd>{inv.due_date} ({inv.payment_terms_days} days)</dd>
        </dl>
      </div>
      <table className="max-w-5xl">
        <thead>
          <tr className="text-left text-slate-500">
            <th className="pr-4">Date</th><th className="pr-4">Booking</th><th className="pr-4">Description</th><th className="text-right">Amount</th>
          </tr>
        </thead>
        <tbody>
          {inv.lines.map((l) => (
            <tr key={l.id} className="border-t align-top">
              <td className="py-1.5 pr-4 text-slate-500">{when(l.occurred_at)}</td>
              <td className="pr-4 font-mono">
                {l.booking_id ? <Link href={bookingHref(l.booking_id)} className="text-indigo-600 hover:underline">{l.booking_reference}</Link> : "—"}
              </td>
              <td className="pr-4">{l.kind === "refund" && <span className="mr-1 text-indigo-600">Refund:</span>}{l.description}</td>
              <td className="text-right">{money(l.amount, l.currency)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t"><td colSpan={3} className="pt-2 pr-4 text-right text-slate-500">Charges</td><td className="pt-2 text-right">{money(inv.charges, inv.currency)}</td></tr>
          <tr><td colSpan={3} className="pr-4 text-right text-slate-500">Refunds</td><td className="text-right">{money(`-${inv.credits}`, inv.currency)}</td></tr>
          <tr><td colSpan={3} className="pr-4 text-right font-semibold">Total</td><td className="text-right font-semibold">{money(inv.total, inv.currency)}</td></tr>
          {Number(inv.credited) > 0 && (
            <tr><td colSpan={3} className="pr-4 text-right text-slate-500">Credit notes</td><td className="text-right">{money(`-${inv.credited}`, inv.currency)}</td></tr>
          )}
          <tr><td colSpan={3} className="pr-4 text-right text-slate-500">Paid</td><td className="text-right">{money(inv.paid, inv.currency)}</td></tr>
          <tr><td colSpan={3} className="pr-4 text-right font-semibold">Outstanding</td><td className="text-right font-semibold">{money(inv.outstanding, inv.currency)}</td></tr>
        </tfoot>
      </table>
      {(inv.credit_notes ?? []).length > 0 && (
        <section className="max-w-5xl">
          <h2 className="mb-1 font-semibold">Credit notes</h2>
          <table>
            <tbody>
              {(inv.credit_notes ?? []).map((n) => (
                <tr key={n.id} className="border-t">
                  <td className="py-1.5 pr-4 font-mono">{n.credit_note_number}</td>
                  <td className="pr-4 text-slate-500">{when(n.created_at)}</td>
                  <td className="pr-4">{n.voids_invoice && <span className="mr-1 font-medium">Void:</span>}{n.reason}</td>
                  <td className="pr-4 text-slate-500">{n.created_by_name ?? ""}</td>
                  <td className="text-right">{money(`-${n.amount}`, n.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {children}
      <p className="max-w-3xl text-slate-500">
        Payments are matched to the oldest invoice first, after any credit notes against the invoice itself. Invoices
        cannot be changed: finance corrects them with a credit note, and other corrections appear on a later invoice.
      </p>
    </div>
  );
}

const BUCKETS = [["current", "Not yet due"], ["days_1_30", "1–30 days"], ["days_31_60", "31–60"], ["days_61_90", "61–90"], ["days_over_90", "90+"]] as const;

export function AgeingTable({ rows, statementHref }: { rows: Schemas["AgeingRow"][]; statementHref?: (partnerId: string) => string }) {
  if (rows.length === 0) return <p className="text-sm text-slate-500">No partners trade on credit.</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          {statementHref && <th className="pr-4">Partner</th>}
          {BUCKETS.map(([k, label]) => <th key={k} className="pr-4 text-right">{label}</th>)}
          <th className="pr-4 text-right">Outstanding</th><th className="pr-4 text-right">Unapplied</th>
          <th className="pr-4 text-right">Not yet invoiced</th><th className="pr-4 text-right">Credit used</th><th className="text-right">Limit</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.partner_id} className="border-t">
            {statementHref && (
              <td className="py-1.5 pr-4"><Link href={statementHref(r.partner_id)} className="text-indigo-600 hover:underline">{r.partner_name}</Link></td>
            )}
            {BUCKETS.map(([k]) => (
              <td key={k} className={`py-1.5 pr-4 text-right ${k !== "current" && Number(r[k]) > 0 ? "text-red-700" : ""}`}>{money(r[k], r.currency)}</td>
            ))}
            <td className="pr-4 text-right font-medium">{money(r.outstanding, r.currency)}</td>
            <td className="pr-4 text-right">{money(r.unapplied, r.currency)}</td>
            <td className="pr-4 text-right">{money(r.unbilled, r.currency)}</td>
            <td className="pr-4 text-right">{money(r.credit_used, r.currency)}</td>
            <td className="text-right">{money(r.credit_limit, r.currency)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function StatementView({ s, invoiceHref }: { s: Schemas["AccountStatement"]; invoiceHref: (id: string) => string }) {
  return (
    <div className="flex flex-col gap-4 text-sm">
      <table className="max-w-5xl">
        <thead>
          <tr className="text-left text-slate-500">
            <th className="pr-4">Date</th><th className="pr-4">Reference</th><th className="pr-4">Description</th>
            <th className="pr-4 text-right">Invoiced</th><th className="pr-4 text-right">Paid</th><th className="text-right">Balance</th>
          </tr>
        </thead>
        <tbody>
          <tr className="border-t text-slate-600">
            <td className="py-1.5 pr-4">{s.date_from}</td><td colSpan={4} className="pr-4">Opening balance</td>
            <td className="text-right">{money(s.opening_balance, s.currency)}</td>
          </tr>
          {s.entries.map((e, n) => (
            <tr key={n} className="border-t">
              <td className="py-1.5 pr-4">{e.date}</td>
              <td className="pr-4 font-mono">
                {e.invoice_id ? <Link href={invoiceHref(e.invoice_id)} className="text-indigo-600 hover:underline">{e.reference}</Link> : e.reference}
              </td>
              <td className="pr-4">{e.description}</td>
              <td className="pr-4 text-right">{Number(e.debit) ? money(e.debit, e.currency) : ""}</td>
              <td className="pr-4 text-right">{Number(e.credit) ? money(e.credit, e.currency) : ""}</td>
              <td className="text-right">{money(e.balance, e.currency)}</td>
            </tr>
          ))}
          <tr className="border-t font-semibold">
            <td className="py-1.5 pr-4">{s.date_to}</td><td colSpan={4} className="pr-4">Closing balance</td>
            <td className="text-right">{money(s.closing_balance, s.currency)}</td>
          </tr>
        </tbody>
      </table>
      <h2 className="mt-2 font-semibold">Ageing today</h2>
      <AgeingTable rows={[s.ageing]} />
    </div>
  );
}

type Money = Record<string, string | number | null | undefined> & { key: string; label: string; currency: string; bookings: number; passengers: number };

/** Report rows with a label, booking counts and money columns. */
export function ReportTable<T extends Money>({ rows, columns }: { rows: T[]; columns: [keyof T & string, string][] }) {
  if (rows.length === 0) return <p className="text-sm text-slate-500">Nothing in this period.</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-4"></th><th className="pr-4 text-right">Bookings</th><th className="pr-4 text-right">Passengers</th>
          {columns.map(([k, label]) => <th key={k} className="pr-4 text-right">{label}</th>)}
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={`${r.key}-${r.currency}`} className="border-t">
            <td className="py-1.5 pr-4">{r.label}</td>
            <td className="pr-4 text-right">{r.bookings}</td>
            <td className="pr-4 text-right">{r.passengers}</td>
            {columns.map(([k]) => <td key={k} className="pr-4 text-right">{money(r[k] as string, r.currency)}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function GroupPicker({ name = "group_by", value, options }: { name?: string; value: string; options: [string, string][] }) {
  return (
    <label className="flex flex-col gap-1"><span className="text-slate-600">Group by</span>
      <select name={name} defaultValue={value} className={inputClass}>
        {options.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
      </select>
    </label>
  );
}
