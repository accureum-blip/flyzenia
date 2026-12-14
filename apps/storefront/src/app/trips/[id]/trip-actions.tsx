"use client";

import { useRouter } from "next/navigation";
import { useActionState } from "react";
import { acceptScheduleChange, cancelTrip, payBalance, retryPayment, type TripActionState } from "../actions";

export function RetryPayment({ bookingId, actionKey }: { bookingId: string; actionKey: string }) {
  const [state, action, pending] = useActionState<TripActionState, FormData>(retryPayment, {});
  return (
    <form action={action} className="flex flex-wrap items-center gap-3">
      <input type="hidden" name="booking_id" value={bookingId} />
      <input type="hidden" name="action_key" value={actionKey} />
      <select name="payment_token" defaultValue="tok_visa" className="rounded-lg border px-3 py-2" aria-label="Test card">
        <option value="tok_visa">Test card — approved</option>
        <option value="tok_decline">Test card — declined</option>
      </select>
      <button disabled={pending} className="rounded-lg bg-brand px-4 py-2 text-white disabled:opacity-50">
        {pending ? "Paying…" : "Pay now"}
      </button>
      {state.error && <span role="alert" className="text-sm text-red-600">{state.error}</span>}
    </form>
  );
}

export function PayBalance({ bookingId, actionKey, label }: { bookingId: string; actionKey: string; label: string }) {
  const [state, action, pending] = useActionState<TripActionState, FormData>(payBalance, {});
  return (
    <form action={action} className="flex flex-wrap items-center gap-3">
      <input type="hidden" name="booking_id" value={bookingId} />
      <input type="hidden" name="action_key" value={actionKey} />
      <select name="payment_token" defaultValue="tok_visa" className="rounded-lg border px-3 py-2" aria-label="Test card">
        <option value="tok_visa">Test card — approved</option>
        <option value="tok_decline">Test card — declined</option>
      </select>
      <button disabled={pending} className="rounded-lg bg-brand px-4 py-2 font-medium text-white disabled:opacity-50">
        {pending ? "Paying…" : label}
      </button>
      {state.error && <span role="alert" className="text-sm text-red-600">{state.error}</span>}
    </form>
  );
}

export function CancelTrip({ bookingId, actionKey, refundable, warning }:
  { bookingId: string; actionKey: string; refundable: boolean; warning?: string }) {
  const [state, action, pending] = useActionState<TripActionState, FormData>(cancelTrip, {});
  return (
    <form action={action} onSubmit={(e) => {
      const msg = warning ?? (refundable ? "Cancel this booking? A cancellation fee may apply."
                             : "Cancel this booking? This fare is non-refundable: only taxes are returned.");
      if (!confirm(msg)) e.preventDefault();
    }}>
      <input type="hidden" name="booking_id" value={bookingId} />
      <input type="hidden" name="action_key" value={actionKey} />
      <button disabled={pending} className="rounded-lg border border-red-300 px-4 py-2 text-red-700 disabled:opacity-50">
        {pending ? "Cancelling…" : "Cancel booking"}
      </button>
      {state.error && <span role="alert" className="ml-3 text-sm text-red-600">{state.error}</span>}
    </form>
  );
}

export function RefreshButton() {
  const router = useRouter();
  return <button onClick={() => router.refresh()} className="text-sm text-brand underline">Refresh status</button>;
}

export function AcceptChange({ bookingId, changeId }: { bookingId: string; changeId: string }) {
  const [state, action, pending] = useActionState<TripActionState, FormData>(acceptScheduleChange, {});
  return (
    <form action={action} className="flex flex-wrap items-center gap-3">
      <input type="hidden" name="booking_id" value={bookingId} />
      <input type="hidden" name="change_id" value={changeId} />
      <button disabled={pending} className="rounded-lg bg-brand px-4 py-2 font-medium text-white disabled:opacity-50">
        {pending ? "Confirming with the airline…" : "Accept new times"}
      </button>
      {state.error && <span role="alert" className="text-sm text-red-600">{state.error}</span>}
    </form>
  );
}
