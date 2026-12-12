import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { CsvLink, RangeForm } from "@/components/finance-ui";
import { money, when } from "@/lib/format";
import { permissionCodes, requireMe } from "@/lib/session";
import { Loading, one, type Query } from "../../desk/ui";
import { openDispute, recoverChargeback, resolveDispute } from "../actions";

export default function PaymentsPage({ searchParams }: PageProps<"/finance/payments">) {
  return (
    <div className="flex flex-col gap-8">
      <h1 className="text-2xl font-semibold">Refunds &amp; chargebacks</h1>
      <Suspense fallback={<Loading />}><Payments searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function Payments({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const range = { from: one(q, "from") ?? null, to: one(q, "to") ?? null };
  const api = await serverApi();
  const [me, { data: disputes, error }, { data: refunds }] = await Promise.all([
    requireMe(),
    api.GET("/v1/admin/finance/disputes"),
    api.GET("/v1/admin/finance/refunds", { params: { query: { ...range, limit: 200 } } }),
  ]);
  if (!disputes) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const canManage = permissionCodes(me).includes("refunds.issue");
  const canRecover = canManage && permissionCodes(me).includes("wallet.manage");
  return (
    <>
      <section className="flex flex-col gap-3">
        <div className="flex items-baseline gap-4">
          <h2 className="font-semibold">Chargebacks</h2>
          <CsvLink path="/v1/admin/finance/disputes" />
        </div>
        <p className="max-w-3xl text-sm text-slate-600">
          Record a chargeback when the payment provider reports one. If it is lost, the amount is posted to the ledger as a
          chargeback loss; if won, nothing is posted.
        </p>
        {canManage && (
          <ActionForm action={openDispute} className="flex flex-wrap items-end gap-3">
            <Field label="Booking reference"><input name="booking_reference" required maxLength={20} className={`${inputClass} w-32 font-mono uppercase`} /></Field>
            <Field label="Amount"><input name="amount" type="number" step="0.01" min="0.01" required className={`${inputClass} w-28`} /></Field>
            <Field label="Reason code"><input name="reason_code" required maxLength={40} placeholder="10.4" className={`${inputClass} w-24`} /></Field>
            <Field label="Provider reference"><input name="provider_reference" maxLength={100} className={`${inputClass} w-40`} /></Field>
            <Field label="Note"><input name="note" maxLength={1000} className={`${inputClass} w-56`} /></Field>
            <Submit>Record chargeback</Submit>
          </ActionForm>
        )}
        {disputes.length === 0 ? <p className="text-sm text-slate-500">No chargebacks.</p> : (
          <table className="text-sm">
            <thead>
              <tr className="text-left text-slate-500">
                <th className="pr-4">Opened</th><th className="pr-4">Booking</th><th className="pr-4">Partner</th><th className="pr-4 text-right">Amount</th>
                <th className="pr-4">Reason</th><th className="pr-4">Status</th><th>Outcome</th>
              </tr>
            </thead>
            <tbody>
              {disputes.map((d) => (
                <tr key={d.id} className="border-t align-top">
                  <td className="py-1.5 pr-4 text-slate-500">{when(d.opened_at)}</td>
                  <td className="pr-4 font-mono"><Link href={`/bookings/${d.booking_id}`} className="text-indigo-600 hover:underline">{d.booking_reference}</Link></td>
                  <td className="pr-4">{d.partner_name ?? "Direct"}</td>
                  <td className="pr-4 text-right">{money(d.amount, d.currency)}</td>
                  <td className="pr-4">{d.reason_code}{d.provider_reference && <span className="text-slate-500"> · {d.provider_reference}</span>}
                    {d.source === "webhook" && <div className="text-xs text-slate-500">reported by the payment provider</div>}</td>
                  <td className={`pr-4 font-medium ${d.status === "lost" ? "text-red-700" : d.status === "won" ? "text-green-700" : ""}`}>{d.status}</td>
                  <td>
                    {d.status === "open" && canManage ? (
                      <ActionForm action={resolveDispute} className="flex items-center gap-2">
                        <input type="hidden" name="dispute_id" value={d.id} />
                        <select name="outcome" className={inputClass}><option value="won">Won</option><option value="lost">Lost</option></select>
                        <input name="note" placeholder="Note" maxLength={1000} className={`${inputClass} w-40`} />
                        <Submit tone="plain">Close</Submit>
                      </ActionForm>
                    ) : (
                      <span className="text-slate-600">{d.resolved_at ? `${when(d.resolved_at)} by ${d.resolved_by_name ?? "the provider"}` : ""} {d.resolution_note}</span>
                    )}
                    {d.recovered_at && <div className="text-xs text-green-700">Charged to the partner {when(d.recovered_at)}</div>}
                    {d.recoverable && canRecover && (
                      <ActionForm action={recoverChargeback} className="mt-1 flex items-center gap-2">
                        <input type="hidden" name="dispute_id" value={d.id} />
                        <Submit tone="plain">Charge to partner&apos;s wallet</Submit>
                      </ActionForm>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <section className="flex flex-col gap-3">
        <div className="flex items-baseline gap-4">
          <h2 className="font-semibold">Refunds</h2>
          <CsvLink path="/v1/admin/finance/refunds" query={range} />
        </div>
        <RangeForm from={range.from ?? undefined} to={range.to ?? undefined} />
        {(refunds ?? []).length === 0 ? <p className="text-sm text-slate-500">No refunds.</p> : (
          <table className="text-sm">
            <thead>
              <tr className="text-left text-slate-500">
                <th className="pr-4">When</th><th className="pr-4">Booking</th><th className="pr-4">Channel</th><th className="pr-4">Partner</th>
                <th className="pr-4">To</th><th className="pr-4">Status</th><th className="pr-4 text-right">Amount</th><th>Reason</th>
              </tr>
            </thead>
            <tbody>
              {(refunds ?? []).map((r) => (
                <tr key={r.id} className="border-t">
                  <td className="py-1.5 pr-4 text-slate-500">{when(r.created_at)}</td>
                  <td className="pr-4 font-mono"><Link href={`/bookings/${r.booking_id}`} className="text-indigo-600 hover:underline">{r.booking_reference}</Link></td>
                  <td className="pr-4">{r.channel}</td>
                  <td className="pr-4">{r.partner_name ?? "—"}</td>
                  <td className="pr-4">{r.method}</td>
                  <td className={`pr-4 ${r.status === "failed" ? "text-red-700" : ""}`}>{r.status}</td>
                  <td className="pr-4 text-right">{money(r.amount, r.currency)}</td>
                  <td className="text-slate-600">{r.reason ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}
