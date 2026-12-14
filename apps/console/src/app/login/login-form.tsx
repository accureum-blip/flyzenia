"use client";

import { useActionState } from "react";
import { signIn, type SignInState } from "./actions";

export function LoginForm({ next, title, subtitle }: { next?: string; title?: string; subtitle?: string }) {
  const [state, action, pending] = useActionState<SignInState, FormData>(signIn, {});
  return (
    <form action={action} className="flex w-full flex-col gap-4">
      {next && <input type="hidden" name="next" value={next} />}
      <div className="mb-2">
        <h1 className="text-3xl font-semibold">{title ?? "Welcome back"}</h1>
        <p className="mt-1.5 text-sm text-slate-500">{subtitle ?? "Sign in to the Flyzenia CRM. Staff, partner and corporate accounts."}</p>
      </div>
      <label className="flex flex-col gap-1.5 text-sm">
        <span className="font-medium text-slate-700">Email</span>
        <input name="email" type="email" required placeholder="you@company.com" autoComplete="email"
               className="rounded-lg border px-3.5 py-2.5 shadow-xs" />
      </label>
      <label className="flex flex-col gap-1.5 text-sm">
        <span className="font-medium text-slate-700">Password</span>
        <input name="password" type="password" required placeholder="••••••••••" autoComplete="current-password"
               className="rounded-lg border px-3.5 py-2.5 shadow-xs" />
      </label>
      {state.error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 ring-1 ring-red-200">{state.error}</p>}
      <button disabled={pending} className="mt-1 rounded-lg bg-slate-900 px-3 py-2.5 font-medium text-white disabled:opacity-50">
        {pending ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}
