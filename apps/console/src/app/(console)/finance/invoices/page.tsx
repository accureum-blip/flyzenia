import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { AgeingTable, CsvLink, InvoiceTable } from "@/components/finance-ui";
import { permissionCodes, requireMe } from "@/lib/session";
import { Loading, one, type Query } from "../../desk/ui";
import { runBilling } from "../actions";

const STATUSES = ["open", "partially_paid", "overdue", "paid", "credit_note"] as const;
type Status = (typeof STATUSES)[number];

export default function InvoicesPage({ searchParams }: PageProps<"/finance/invoices">) {
  return (
    <div className="flex flex-col gap-8">
      <header>
        <h1 className="text-2xl font-semibold">Invoices &amp; ageing</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Partners trading on credit are invoiced on the 1st of each month for the previous month&apos;s bookings charged
          to their account, less refunds to it. Settlements are matched to the oldest invoice first.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Invoices searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function Invoices({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const query = {
    partner_id: one(q, "partner_id") ?? null,
    status: (STATUSES as readonly string[]).includes(one(q, "status") ?? "") ? (one(q, "status") as Status) : null,
    from: one(q, "from") ?? null,
    to: one(q, "to") ?? null,
  };
  const api = await serverApi();
  const [me, { data: invoices, error }, { data: ageing }] = await Promise.all([
    requireMe(),
    api.GET("/v1/admin/finance/invoices", { params: { query } }),
    api.GET("/v1/admin/finance/ageing"),
  ]);
  if (!invoices) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const canBill = permissionCodes(me).includes("invoices.manage");
  const today = new Date().toISOString().slice(0, 10);
  return (
    <>
      <section className="flex flex-col gap-2">
        <div className="flex items-baseline gap-4">
          <h2 className="font-semibold">Ageing</h2>
          <CsvLink path="/v1/admin/finance/ageing" />
        </div>
        <AgeingTable rows={ageing ?? []} statementHref={(id) => `/finance/statement/${id}`} />
      </section>
      {canBill && (
        <section>
          <h2 className="mb-2 font-semibold">Invoice now</h2>
          <ActionForm action={runBilling} className="flex flex-wrap items-end gap-3">
            <Field label="Up to and including"><input name="period_to" type="date" max={today} defaultValue={today} required className={inputClass} /></Field>
            <Field label="Partner">
              <select name="partner_id" className={inputClass} defaultValue="">
                <option value="">Every partner on credit</option>
                {(ageing ?? []).map((a) => <option key={a.partner_id} value={a.partner_id}>{a.partner_name}</option>)}
              </select>
            </Field>
            <Submit>Issue invoices</Submit>
          </ActionForm>
        </section>
      )}
      <section className="flex flex-col gap-3">
        <div className="flex items-baseline gap-4">
          <h2 className="font-semibold">Invoices</h2>
          <CsvLink path="/v1/admin/finance/invoices" query={query} />
        </div>
        <form className="flex flex-wrap items-end gap-2 text-sm">
          <label className="flex flex-col gap-1"><span className="text-slate-600">Partner</span>
            <select name="partner_id" defaultValue={query.partner_id ?? ""} className={inputClass}>
              <option value="">All</option>
              {(ageing ?? []).map((a) => <option key={a.partner_id} value={a.partner_id}>{a.partner_name}</option>)}
            </select></label>
          <label className="flex flex-col gap-1"><span className="text-slate-600">Status</span>
            <select name="status" defaultValue={query.status ?? ""} className={inputClass}>
              <option value="">All</option>
              {STATUSES.map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
            </select></label>
          <label className="flex flex-col gap-1"><span className="text-slate-600">Issued from</span>
            <input name="from" type="date" defaultValue={query.from ?? ""} className={inputClass} /></label>
          <label className="flex flex-col gap-1"><span className="text-slate-600">to</span>
            <input name="to" type="date" defaultValue={query.to ?? ""} className={inputClass} /></label>
          <button className="rounded-lg border px-3 py-1.5">Filter</button>
        </form>
        <InvoiceTable rows={invoices} href={(id) => `/finance/invoices/${id}`} showPartner />
      </section>
    </>
  );
}
