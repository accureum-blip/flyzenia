import { newActionKey } from "@flyzenia/web-core/server";
import { ActionForm, inputClass, Submit } from "@/components/action-form";
import { recordPayout } from "@/app/(console)/tenants/actions";

/** Staff: record the bank transfer that pays an agency what it is owed in one currency. */
export function PayoutForm({ tenantId, currency }: { tenantId: string; currency: string }) {
  return (
    <ActionForm action={recordPayout} className="flex flex-wrap items-center gap-2">
      <input type="hidden" name="tenant_id" value={tenantId} />
      <input type="hidden" name="currency" value={currency} />
      <input type="hidden" name="action_key" value={newActionKey()} />
      <input name="reference" required maxLength={100} placeholder="Bank transfer reference" aria-label="Bank transfer reference" className={`${inputClass} w-48`} />
      <Submit tone="plain">Record payout</Submit>
    </ActionForm>
  );
}
