"use client";

import { useActionState } from "react";
import { createAccountFromGuest, type ClaimState } from "./actions";

const input = "rounded-lg border px-3 py-2 w-full";

export function ClaimForm({ email }: { email: string }) {
  const [state, action, pending] = useActionState<ClaimState, FormData>(createAccountFromGuest, {});
  if (state.message) return <p role="status" className="card p-5 text-emerald-700">{state.message}</p>;
  return (
    <form action={action} className="grid max-w-xl gap-3 card p-5">
      <label className="text-sm text-slate-600">Your name
        <input name="full_name" autoComplete="name" className={input} />
      </label>
      <label className="text-sm text-slate-600">Email
        <input name="email" type="email" required defaultValue={email} autoComplete="email" className={input} />
      </label>
      <label className="text-sm text-slate-600">Password (at least 10 characters, letters and numbers)
        <input name="password" type="password" required minLength={10} autoComplete="new-password" className={input} />
      </label>
      <label className="text-sm text-slate-600">Confirm password
        <input name="confirm" type="password" required minLength={10} autoComplete="new-password" className={input} />
      </label>
      {state.error && <p role="alert" className="text-sm text-red-600">{state.error}</p>}
      <button disabled={pending} className="justify-self-start rounded-lg bg-brand px-5 py-2.5 font-medium text-white disabled:opacity-50">
        {pending ? "Creating…" : "Create my account"}
      </button>
    </form>
  );
}
