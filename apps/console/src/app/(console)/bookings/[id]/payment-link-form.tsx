import { ActionForm, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { sendPaymentLink } from "../actions";

/** Agency desk: email the customer a link to pay by card on the agency's site (or copy it to send another way). */
export function PaymentLinkForm({ tenantId, bookingId, email, expires }: { tenantId: string; bookingId: string; email: string; expires: string }) {
  return (
    <section className="flex max-w-3xl flex-col gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3">
      <h2 className="font-semibold">Waiting for the customer to pay</h2>
      <p className="text-slate-700">The airline holds this price until {when(expires)}. Send the customer a link to pay by card on your site.</p>
      <div className="flex flex-wrap gap-3">
        <ActionForm action={sendPaymentLink} className="flex flex-col gap-2">
          <input type="hidden" name="tenant_id" value={tenantId} />
          <input type="hidden" name="booking_id" value={bookingId} />
          <input type="hidden" name="email" value="true" />
          <div><Submit>Email payment link to {email}</Submit></div>
        </ActionForm>
        <ActionForm action={sendPaymentLink} className="flex flex-col gap-2">
          <input type="hidden" name="tenant_id" value={tenantId} />
          <input type="hidden" name="booking_id" value={bookingId} />
          <input type="hidden" name="email" value="false" />
          <div><Submit tone="plain">Copy link only</Submit></div>
        </ActionForm>
      </div>
    </section>
  );
}
