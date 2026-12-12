import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, inputClass, Submit } from "@/components/action-form";
import { money, when } from "@/lib/format";
import { Loading, one, type Query } from "../../desk/ui";
import { confirmBankTransfer, rejectBankTransfer } from "../actions";

const FILTERS = [["pending", "Waiting"], ["credited", "Credited"], ["rejected", "Rejected"]] as const;
type Status = (typeof FILTERS)[number][0];

export default function BankTransfersPage({ searchParams }: PageProps<"/finance/bank-transfers">) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Bank transfers</h1>
      <Suspense fallback={<Loading />}><Transfers searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function Transfers({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const status = (one(q, "status") ?? "pending") as Status;
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/admin/finance/bank-transfers", { params: { query: { status } } });
  if (!data) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  return (
    <div className="flex flex-col gap-4 text-sm">
      <p className="max-w-3xl text-slate-600">
        Partners tell us when they have sent a wallet top-up by bank transfer. Once the money is on the bank statement,
        confirm the amount that actually arrived: the wallet is credited with it and the partner is emailed. Reject a
        transfer that never arrived, with a reason the partner will see.
      </p>
      <nav className="flex gap-3">
        {FILTERS.map(([value, label]) => (
          <Link key={value} href={`/finance/bank-transfers?status=${value}`}
                className={status === value ? "font-semibold underline" : "text-indigo-600"}>{label}</Link>
        ))}
      </nav>
      {data.length === 0 ? <p className="text-slate-500">Nothing here.</p> : (
        <table className="w-full max-w-6xl">
          <thead className="text-left text-xs text-slate-500">
            <tr><th className="py-1 pr-4">Partner</th><th className="pr-4">Notified</th><th className="pr-4">Reference</th><th className="pr-4 text-right">Amount</th>
              <th className="pr-4">Note</th><th>{status === "pending" ? "Decision" : "Outcome"}</th></tr>
          </thead>
          <tbody>
            {data.map((t) => (
              <tr key={t.id} className="border-t align-top">
                <td className="py-2 pr-4"><Link href={`/partners/${t.partner_id}`} className="font-medium text-indigo-600 hover:underline">{t.partner_name}</Link>
                  <div className="font-mono text-xs text-slate-500">{t.partner_code}</div></td>
                <td className="pr-4">{when(t.created_at)}<div className="text-xs text-slate-500">by {t.requested_by_name ?? "—"}</div></td>
                <td className="pr-4 font-mono">{t.reference}</td>
                <td className="pr-4 text-right tabular-nums">{money(t.amount, t.currency)}</td>
                <td className="pr-4">{t.note ?? "—"}</td>
                <td>
                  {t.status === "pending" ? (
                    <div className="flex flex-col gap-2">
                      <ActionForm action={confirmBankTransfer} className="flex flex-wrap items-center gap-2">
                        <input type="hidden" name="transfer_id" value={t.id} />
                        <input name="amount_received" type="number" step="0.01" min="0.01" required defaultValue={t.amount} aria-label="Amount received" className={`${inputClass} w-32`} />
                        <input name="note" placeholder="Note (optional)" className={`${inputClass} w-40`} />
                        <Submit>Credit wallet</Submit>
                      </ActionForm>
                      <ActionForm action={rejectBankTransfer} className="flex flex-wrap items-center gap-2">
                        <input type="hidden" name="transfer_id" value={t.id} />
                        <input name="reason" required minLength={5} placeholder="Reason, shown to the partner" className={`${inputClass} w-64`} />
                        <Submit tone="danger">Reject</Submit>
                      </ActionForm>
                    </div>
                  ) : (
                    <span>
                      {t.status === "credited" ? `Credited ${money(t.amount_received, t.currency)}` : "Rejected"}
                      {t.decided_by_name && ` by ${t.decided_by_name}`}{t.decision_note && `: ${t.decision_note}`}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
