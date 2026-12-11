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
    <form action={action} className="flex w-full max-w-sm flex-col gap-3">
      <input type="hidden" name="next" value={next} />
      <h1 className="text-2xl font-semibold">{mode === "signin" ? "Sign in" : "Create an account"}</h1>
      {mode === "signup" && (
        <input name="full_name" placeholder="Full name" className="rounded border px-3 py-2" />
      )}
      <input name="email" type="email" required placeholder="Email" autoComplete="email"
             className="rounded border px-3 py-2" />
      <input name="password" type="password" required minLength={10} placeholder="Password"
             autoComplete={mode === "signin" ? "current-password" : "new-password"}
             className="rounded border px-3 py-2" />
      {state.error && <p role="alert" className="text-sm text-red-600">{state.error}</p>}
      {state.message && <p className="text-sm text-green-700">{state.message}</p>}
      <button disabled={pending} className="rounded bg-brand px-3 py-2 font-medium text-white disabled:opacity-50">
        {pending ? "Please wait…" : mode === "signin" ? "Sign in" : "Sign up"}
      </button>
      {allowSignup && (
        <button type="button" className="text-sm text-brand underline"
                onClick={() => setMode(mode === "signin" ? "signup" : "signin")}>
          {mode === "signin" ? "New here? Create an account" : "Have an account? Sign in"}
        </button>
      )}
    </form>
  );
}
