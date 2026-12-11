import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { ApiBillTable } from "@/components/api-client-ui";
import { CsvLink } from "@/components/finance-ui";
import { permissionCodes, requireMe } from "@/lib/session";
import { apiBillPaid, runApiBills } from "../../api-clients/actions";
import { Loading, one, type Query } from "../../desk/ui";

const STATUSES = ["open", "overdue", "paid"] as const;

export default function ApiBillsPage({ searchParams }: PageProps<"/finance/api-bills">) {
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">API usage bills</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          API clients are billed on the 1st of each month for the month before: the plan fee, requests above the
          allowance and a fee per ticketed booking. Issued bills are posted to the ledger as amounts owed; recording a
          payment clears them.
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
  const me = await requireMe();
  const codes = permissionCodes(me);
  const [{ data: bills, error }, { data: clients }] = await Promise.all([
    api.GET("/v1/admin/api-bills", { params: { query: { status } } }),
    codes.includes("api_clients.manage") ? api.GET("/v1/admin/api-clients") : Promise.resolve({ data: [] }),
  ]);
  if (!bills) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const canManage = codes.includes("invoices.manage");
  const now = new Date();
  const lastMonth = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 1, 1)).toISOString().slice(0, 7);
  return (
    <>
      {canManage && (
        <ActionForm action={runApiBills} className="flex flex-wrap items-end gap-3">
          <Field label="Month"><input name="month" type="month" required max={lastMonth} defaultValue={lastMonth} className={inputClass} /></Field>
          <Field label="Client">
            <select name="api_client_id" defaultValue="" className={inputClass}>
              <option value="">Every client</option>
              {(clients ?? []).map((c) => <option key={c.id} value={c.id}>{c.name} · {c.partner_name}</option>)}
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
        <CsvLink path="/v1/admin/api-bills" query={{ status }} />
      </div>
      <ApiBillTable rows={bills} showClient action={canManage ? (b) => b.status !== "paid" && (
        <ActionForm action={apiBillPaid} className="flex items-center gap-2">
          <input type="hidden" name="bill_id" value={b.id} />
          <input name="reference" required minLength={2} placeholder="Bank reference" className={`${inputClass} w-36`} />
          <Submit tone="plain">Paid</Submit>
        </ActionForm>
      ) : undefined} />
    </>
  );
}
