import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { runReconciliation } from "../actions";

export default function ReconciliationPage() {
  return (
    <Suspense fallback={<p className="text-sm text-slate-400">Loading…</p>}>
      <Runs />
    </Suspense>
  );
}

async function Runs() {
  const api = await serverApi();
  const { data: runs, error } = await api.GET("/v1/admin/reconciliation/runs");
  if (!runs) return <p className="text-sm text-slate-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">Ledger reconciliation</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Compares every partner wallet, credit account and earnings balance with the double-entry ledger, checks that
          holds match authorised payments, and that the ledger balances per currency. Runs hourly; a mismatch is logged
          as an error for the on-call engineer.
        </p>
      </header>
      <ActionForm action={runReconciliation} className="flex items-center gap-3">
        <Submit>Run now</Submit>
      </ActionForm>
      {runs.length === 0 ? <p className="text-sm text-slate-500">No runs yet.</p> : (
        <table className="text-sm">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="pr-4">Started</th><th className="pr-4">Status</th><th className="pr-4">Checks</th>
              <th className="pr-4">By</th><th>Mismatches</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((r) => (
              <tr key={r.id} className="border-t align-top">
                <td className="py-1.5 pr-4 text-slate-500">{when(r.started_at)}</td>
                <td className={`pr-4 font-medium ${r.status === "ok" ? "text-green-700" : "text-red-700"}`}>{r.status}</td>
                <td className="pr-4">{r.checks}</td>
                <td className="pr-4">{r.triggered_by_name ?? "schedule"}</td>
                <td className="font-mono text-xs">
                  {r.mismatches.map((m, i) => <div key={i}>{JSON.stringify(m)}</div>)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
