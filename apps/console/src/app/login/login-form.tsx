"use client";

import { useActionState } from "react";
import { signIn, type SignInState } from "./actions";

export function LoginForm() {
  const [state, action, pending] = useActionState<SignInState, FormData>(signIn, {});
  return (
    <form action={action} className="flex w-full max-w-sm flex-col gap-3">
      <h1 className="text-2xl font-semibold">Flyzenia Console</h1>
      <p className="text-sm text-gray-500">Staff, partner and corporate accounts. Access is by invitation.</p>
      <input name="email" type="email" required placeholder="Email" autoComplete="email"
             className="rounded border px-3 py-2" />
      <input name="password" type="password" required placeholder="Password" autoComplete="current-password"
             className="rounded border px-3 py-2" />
      {state.error && <p role="alert" className="text-sm text-red-600">{state.error}</p>}
      <button disabled={pending} className="rounded bg-slate-900 px-3 py-2 font-medium text-white disabled:opacity-50">
        {pending ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}
