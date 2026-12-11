import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { BillTable } from "@/components/billing-ui";
import { CsvLink } from "@/components/finance-ui";
import { permissionCodes, requireMe } from "@/lib/session";
import { Loading, one, type Query } from "../../desk/ui";
import { billPaid, runBills } from "../../tenants/actions";

const STATUSES = ["open", "overdue", "paid"] as const;

export default function SubscriptionBillsPage({ searchParams }: PageProps<"/finance/subscriptions">) {
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">Brand subscription bills</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          White-label brands are billed on the 1st of each month for the month before. Issued bills are posted to the ledger
          as amounts owed by the brand; recording a payment clears them.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Bills searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function Bills({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const status = (STATUSES as readonly string[]).includes(one(q, "status") ?? "") ? (one(q, "status") as (typeof STATUSES)[number]) : null;
  const api = await serverApi();
  const [me, { data: bills, error }, { data: tenants }] = await Promise.all([
    requireMe(), api.GET("/v1/admin/tenant-bills", { params: { query: { status } } }), api.GET("/v1/admin/tenants"),
  ]);
  if (!bills) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const canManage = permissionCodes(me).includes("invoices.manage");
  const now = new Date();
  const lastMonth = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 1, 1)).toISOString().slice(0, 7);
  return (
    <>
      {canManage && (
        <ActionForm action={runBills} className="flex flex-wrap items-end gap-3">
          <Field label="Month"><input name="month" type="month" required max={lastMonth} defaultValue={lastMonth} className={inputClass} /></Field>
          <Field label="Brand">
            <select name="tenant_id" defaultValue="" className={inputClass}>
              <option value="">Every brand</option>
              {(tenants ?? []).filter((t) => t.kind === "white_label").map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </Field>
          <Submit>Issue bills</Submit>
        </ActionForm>
      )}
      <div className="flex items-end gap-4 text-sm">
        <form className="flex items-end gap-2">
          <select name="status" defaultValue={status ?? ""} className={inputClass} aria-label="Status">
            <option value="">All</option>{STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <button className="rounded-lg border px-3 py-1.5">Filter</button>
        </form>
        <CsvLink path="/v1/admin/tenant-bills" query={{ status }} />
      </div>
      <BillTable rows={bills} showBrand action={canManage ? (b) => b.status !== "paid" && (
        <ActionForm action={billPaid} className="flex items-center gap-2">
          <input type="hidden" name="bill_id" value={b.id} />
          <input name="reference" required minLength={2} placeholder="Bank reference" className={`${inputClass} w-36`} />
          <Submit tone="plain">Paid</Submit>
        </ActionForm>
      ) : undefined} />
    </>
  );
}
