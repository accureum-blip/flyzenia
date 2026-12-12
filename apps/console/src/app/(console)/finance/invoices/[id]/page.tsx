import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { InvoiceView } from "@/components/finance-ui";
import { money } from "@/lib/format";
import { permissionCodes, requireMe } from "@/lib/session";
import { creditInvoice } from "../../actions";
import { Loading } from "../../../desk/ui";

export default function InvoicePage({ params }: PageProps<"/finance/invoices/[id]">) {
  return <Suspense fallback={<Loading />}><Invoice params={params} /></Suspense>;
}

async function Invoice({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const [me, { data, error }] = await Promise.all([
    requireMe(), api.GET("/v1/admin/finance/invoices/{invoice_id}", { params: { path: { invoice_id: id } } }),
  ]);
  if (!data) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Invoice not found."}</p>;
  const canCredit = permissionCodes(me).includes("invoices.manage") && Number(data.outstanding) > 0;
  return (
    <InvoiceView inv={data} bookingHref={(b) => `/bookings/${b}`} csvPath={`/v1/admin/finance/invoices/${id}`}>
      {canCredit && (
        <section className="flex max-w-4xl flex-col gap-2 rounded-lg border p-3">
          <h2 className="font-semibold">Credit note</h2>
          <p className="text-slate-500">
            Reduces what the partner owes on this invoice (up to {money(data.outstanding, data.currency)}) and emails them.
            Leave the amount empty to void the invoice: everything still outstanding is credited.
          </p>
          <ActionForm action={creditInvoice} className="flex flex-wrap items-end gap-3">
            <input type="hidden" name="invoice_id" value={data.id} />
            <Field label={`Amount (${data.currency})`}><input name="amount" type="number" step="0.01" min="0.01" max={data.outstanding} placeholder="All (void)" className={`${inputClass} w-36`} /></Field>
            <Field label="Reason (shown to the partner)"><input name="reason" required minLength={5} maxLength={500} className={`${inputClass} w-96`} /></Field>
            <Submit tone="danger">Issue credit note</Submit>
          </ActionForm>
        </section>
      )}
    </InvoiceView>
  );
}
