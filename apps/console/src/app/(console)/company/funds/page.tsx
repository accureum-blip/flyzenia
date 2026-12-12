import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { EarningsStatement, FundsCards, TransactionsTable } from "@/components/funds-ui";
import { permissionCodes, requireMe } from "@/lib/session";
import { money, when } from "@/lib/format";
import { notifyBankTransfer, topUp } from "../../finance/actions";

export default function FundsPage() {
  return (
    <Suspense fallback={<p className="text-sm text-slate-400">Loading…</p>}>
      <Funds />
    </Suspense>
  );
}

async function Funds() {
  const api = await serverApi();
  const [me, { data: s, error }, { data: txns }, { data: earnings }, { data: transfers }] = await Promise.all([
    requireMe(),
    api.GET("/v1/partner/funds"),
    api.GET("/v1/partner/funds/transactions", { params: { query: { limit: 100 } } }),
    api.GET("/v1/partner/earnings"),
    api.GET("/v1/partner/wallet/bank-transfers"),
  ]);
  if (!s) return <p className="text-sm text-slate-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const canTopUp = permissionCodes(me).includes("wallet.topup") && s.wallet != null;
  const href = (id: string) => `/desk/bookings/${id}`;
  return (
    <div className="flex flex-col gap-8">
      <h1 className="text-2xl font-semibold">Wallet &amp; credit</h1>
      <FundsCards s={s} />
      {canTopUp && (
        <section>
          <h2 className="mb-2 font-semibold">Top up the wallet</h2>
          <ActionForm action={topUp} className="flex items-end gap-3">
            <input type="hidden" name="action_key" value={newActionKey()} />
            <Field label={`Amount (${s.currency})`}><input name="amount" type="number" step="0.01" min="1" required className={inputClass} /></Field>
            <Field label="Card">
              <select name="payment_token" className={inputClass}>
                <option value="tok_visa">Test card: approved</option>
                <option value="tok_decline">Test card: declined</option>
              </select>
            </Field>
            <Submit>Add funds</Submit>
          </ActionForm>
          <h3 className="mt-5 mb-1 text-sm font-semibold">Or pay by bank transfer</h3>
          <p className="mb-2 max-w-3xl text-sm text-slate-600">
            Send the money to our bank account, then tell us here. Our finance team credits your wallet with what arrives,
            usually within one working day.
          </p>
          <ActionForm action={notifyBankTransfer} className="flex flex-wrap items-end gap-3">
            <Field label={`Amount sent (${s.currency})`}><input name="amount" type="number" step="0.01" min="1" required className={inputClass} /></Field>
            <Field label="Transfer reference"><input name="reference" required minLength={3} maxLength={100} className={`${inputClass} font-mono`} /></Field>
            <Field label="Note"><input name="note" maxLength={500} className={inputClass} /></Field>
            <Submit tone="plain">I&apos;ve sent it</Submit>
          </ActionForm>
        </section>
      )}
      {transfers && transfers.length > 0 && (
        <section>
          <h2 className="mb-2 font-semibold">Bank transfers</h2>
          <table className="w-full max-w-4xl text-sm">
            <thead className="text-left text-xs text-slate-500"><tr><th className="py-1 pr-4">Sent</th><th className="pr-4">Reference</th><th className="pr-4 text-right">Amount</th><th className="pr-4">Status</th><th>Finance note</th></tr></thead>
            <tbody>
              {transfers.map((t) => (
                <tr key={t.id} className="border-t">
                  <td className="py-1.5 pr-4">{when(t.created_at)}</td>
                  <td className="pr-4 font-mono">{t.reference}</td>
                  <td className="pr-4 text-right tabular-nums">{money(t.amount, t.currency)}</td>
                  <td className="pr-4">
                    {t.status === "credited" ? <span className="text-green-700">credited {money(t.amount_received, t.currency)}</span>
                      : t.status === "rejected" ? <span className="text-red-700">not received</span> : <span className="text-amber-700">waiting for the money</span>}
                  </td>
                  <td>{t.decision_note ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      <section>
        <h2 className="mb-2 font-semibold">Movements</h2>
        <TransactionsTable rows={txns ?? []} bookingHref={href} />
      </section>
      {earnings && (
        <section>
          <h2 className="mb-2 font-semibold">Commission &amp; markup statement</h2>
          <EarningsStatement s={earnings} bookingHref={href} />
        </section>
      )}
    </div>
  );
}
