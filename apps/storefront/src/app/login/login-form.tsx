"use client";

import { useSearchParams } from "next/navigation";
import { useActionState, useState } from "react";
import { signIn, signUp, type AuthFormState } from "./actions";

export function LoginForm({ allowSignup }: { allowSignup: boolean }) {
  const next = useSearchParams().get("next") ?? "/";
  const [mode, setMode] = useState<"signin" | "signup">("signin");
  const [state, action, pending] = useActionState<AuthFormState, FormData>(
    mode === "signin" ? signIn : signUp,
    {},
  );

  return (
    <form action={action} className="card animate-fade-up flex w-full max-w-md flex-col gap-4 p-8">
      <input type="hidden" name="next" value={next} />
      <div className="mb-1 flex flex-col items-center text-center">
        <span className="mb-4 grid h-12 w-12 place-items-center rounded-2xl bg-gradient-to-br from-brand to-brand-deep text-white shadow-md">
          <svg viewBox="0 0 24 24" className="h-6 w-6 -rotate-45" fill="currentColor" aria-hidden>
            <path d="M21 15.5v-2l-8-5V3.5a1.5 1.5 0 00-3 0V8.5l-8 5v2l8-2.5V18l-2 1.5V21l3.5-1 3.5 1v-1.5L13 18v-5z" />
          </svg>
        </span>
        <h1 className="text-2xl font-semibold text-slate-900">{mode === "signin" ? "Welcome back" : "Create an account"}</h1>
        <p className="mt-1 text-sm text-slate-500">
          {mode === "signin" ? "Sign in to manage your trips and book faster." : "Save travellers and see all your trips in one place."}
        </p>
      </div>
      {mode === "signup" && (
        <input name="full_name" placeholder="Full name" className="rounded-xl border px-3.5 py-2.5" />
      )}
      <input name="email" type="email" required placeholder="Email" autoComplete="email"
             className="rounded-xl border px-3.5 py-2.5" />
      <input name="password" type="password" required minLength={10} placeholder="Password"
             autoComplete={mode === "signin" ? "current-password" : "new-password"}
             className="rounded-xl border px-3.5 py-2.5" />
      {state.error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 ring-1 ring-red-200">{state.error}</p>}
      {state.message && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700 ring-1 ring-emerald-200">{state.message}</p>}
      <button disabled={pending} className="rounded-xl bg-brand px-3 py-2.5 font-semibold text-white disabled:opacity-50">
        {pending ? "Please wait…" : mode === "signin" ? "Sign in" : "Sign up"}
      </button>
      {allowSignup && (
        <button type="button" className="border-t pt-4 text-sm font-medium text-brand hover:underline"
                onClick={() => setMode(mode === "signin" ? "signup" : "signin")}>
          {mode === "signin" ? "New here? Create an account" : "Have an account? Sign in"}
        </button>
      )}
    </form>
  );
}
