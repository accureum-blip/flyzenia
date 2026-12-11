"use client";

import { useActionState } from "react";
import { cancelBooking } from "../actions";

export function CancelForm({ bookingId, actionKey }: { bookingId: string; actionKey: string }) {
  const [state, action, pending] = useActionState(cancelBooking, {});
  return (
    <form action={action} onSubmit={(e) => { if (!confirm("Cancel this booking with the supplier and refund?")) e.preventDefault(); }}
          className="flex items-center gap-2 text-sm">
      <input type="hidden" name="booking_id" value={bookingId} />
      <input type="hidden" name="action_key" value={actionKey} />
      <input name="reason" placeholder="Reason" className="rounded-lg border px-3 py-1.5" />
      <button disabled={pending} className="rounded-lg border border-red-300 px-3 py-1.5 text-red-700">Cancel booking</button>
      {state.error && <span role="alert" className="text-red-600">{state.error}</span>}
    </form>
  );
}
