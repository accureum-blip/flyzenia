import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { createAgencyCustomer } from "../../desk/actions";

/** Pick one of the agency's customers; the page reloads with ?customer=<id>. */
export async function CustomerPicker() {
  const api = await serverApi();
  const { data } = await api.GET("/v1/admin/customers", { params: { query: { status: "active", limit: 200 } } });
  const rows = data?.items ?? [];
  if (!rows.length) return <p className="text-sm text-slate-500">No customers yet: create one below.</p>;
  return (
    <form className="flex gap-2 text-sm">
      <select name="customer" required className={inputClass} aria-label="Customer">
        {rows.map((c) => <option key={c.id} value={c.id}>{c.full_name}{c.email ? ` · ${c.email}` : ""}</option>)}
      </select>
      <button className="rounded-lg bg-slate-900 px-3 py-1.5 text-white">Continue</button>
    </form>
  );
}

/** Add a customer to the agency's list and come back to `returnTo` with them selected. */
export function NewCustomer({ tenantId, returnTo }: { tenantId: string; returnTo: string }) {
  return (
    <details className="rounded-lg border p-3">
      <summary className="cursor-pointer text-sm">New customer</summary>
      <ActionForm action={createAgencyCustomer} className="mt-3 grid grid-cols-2 gap-3">
        <input type="hidden" name="tenant_id" value={tenantId} />
        <input type="hidden" name="action_key" value={newActionKey()} />
        <input type="hidden" name="return_to" value={returnTo} />
        <Field label="Name"><input name="full_name" required minLength={2} className={inputClass} /></Field>
        <Field label="Type">
          <select name="customer_type" className={inputClass}><option value="individual">Individual</option><option value="company">Company</option></select>
        </Field>
        <Field label="Email (for the payment link)"><input name="email" type="email" required className={inputClass} /></Field>
        <Field label="Phone"><input name="phone" type="tel" className={inputClass} /></Field>
        <div><Submit>Create and continue</Submit></div>
      </ActionForm>
    </details>
  );
}
