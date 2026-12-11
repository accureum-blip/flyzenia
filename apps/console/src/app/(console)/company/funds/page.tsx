import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { EarningsStatement, FundsCards, TransactionsTable } from "@/components/funds-ui";
import { permissionCodes, requireMe } from "@/lib/session";
import { topUp } from "../../finance/actions";

export default function FundsPage() {
  return (
    <Suspense fallback={<p className="text-sm text-slate-400">Loading…</p>}>
      <Funds />
    </Suspense>
  );
}

async function Funds() {
  const api = await serverApi();
  const [me, { data: s, error }, { data: txns }, { data: earnings }] = await Promise.all([
    requireMe(),
    api.GET("/v1/partner/funds"),
    api.GET("/v1/partner/funds/transactions", { params: { query: { limit: 100 } } }),
    api.GET("/v1/partner/earnings"),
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
