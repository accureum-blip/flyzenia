"use client";

import { useActionState } from "react";
import { payByLink, type PayState } from "./actions";

export function PayForm({ token, total }: { token: string; total: string }) {
  const [state, action, pending] = useActionState<PayState, FormData>(payByLink, {});
  return (
    <form action={action} className="flex flex-wrap items-center gap-3">
      <input type="hidden" name="token" value={token} />
      <select name="payment_token" defaultValue="tok_visa" className="rounded-lg border px-3 py-2" aria-label="Test card">
        <option value="tok_visa">Test card — approved</option>
        <option value="tok_decline">Test card — declined</option>
      </select>
      <button disabled={pending} className="rounded-lg bg-brand px-5 py-2 text-white disabled:opacity-50">
        {pending ? "Paying…" : `Pay ${total}`}
      </button>
      {state.error && <span role="alert" className="text-sm text-red-600">{state.error}</span>}
    </form>
  );
}
