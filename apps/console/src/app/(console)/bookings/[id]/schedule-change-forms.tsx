"use client";

import { useActionState } from "react";
import { acceptScheduleChange, syncScheduleChanges } from "../actions";

export function AcceptChangeForm({ bookingId, changeId }: { bookingId: string; changeId: string }) {
  const [state, action, pending] = useActionState(acceptScheduleChange, {});
  return (
    <form action={action} onSubmit={(e) => { if (!confirm("Accept the airline's new times for this booking?")) e.preventDefault(); }}
          className="flex items-center gap-2 text-sm">
      <input type="hidden" name="booking_id" value={bookingId} />
      <input type="hidden" name="change_id" value={changeId} />
      <button disabled={pending} className="rounded-lg bg-slate-900 px-3 py-1.5 text-white disabled:opacity-50">
        {pending ? "Accepting…" : "Accept new times"}
      </button>
      {state.error && <span role="alert" className="text-red-600">{state.error}</span>}
    </form>
  );
}

export function SyncChangesForm({ bookingId }: { bookingId: string }) {
  const [state, action, pending] = useActionState(syncScheduleChanges, {});
  return (
    <form action={action} className="flex items-center gap-2 text-sm">
      <input type="hidden" name="booking_id" value={bookingId} />
      <button disabled={pending} className="font-medium text-indigo-600 hover:underline disabled:opacity-50">
        {pending ? "Checking…" : "Check supplier for schedule changes"}
      </button>
      {state.message && <span role="status" className="text-slate-500">{state.message}</span>}
      {state.error && <span role="alert" className="text-red-600">{state.error}</span>}
    </form>
  );
}
