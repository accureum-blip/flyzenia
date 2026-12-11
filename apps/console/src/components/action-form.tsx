"use client";

import { useActionState, type ReactNode } from "react";
import { useFormStatus } from "react-dom";
import type { FormState } from "@/lib/forms";

type Action = (state: FormState, form: FormData) => Promise<FormState>;

/** A form bound to a server action, with pending state and an inline result message. */
export function ActionForm({ action, children, className }: { action: Action; children: ReactNode; className?: string }) {
  const [state, formAction] = useActionState(action, {});
  return (
    <form action={formAction} className={className}>
      {children}
      {state.error && <p role="alert" className="rounded-lg bg-red-50 px-2.5 py-1.5 text-xs text-red-700 ring-1 ring-red-200">{state.error}</p>}
      {state.ok && <p role="status" className="rounded-lg bg-emerald-50 px-2.5 py-1.5 text-xs text-emerald-700 ring-1 ring-emerald-200">{state.ok}</p>}
      {state.secret && (
        <div className="flex flex-col gap-1 rounded-lg border border-amber-300 bg-amber-50 p-2 text-xs">
          <span className="font-medium text-amber-900">Copy it now: it is shown only once.</span>
          <input readOnly value={state.secret} aria-label="Secret" onFocus={(e) => e.currentTarget.select()}
                 className="w-full rounded-lg border bg-white px-2 py-1 font-mono" />
        </div>
      )}
      {state.link && (
        <input readOnly value={state.link} aria-label="Link" onFocus={(e) => e.currentTarget.select()}
               className="w-full rounded-lg border bg-slate-50 px-2 py-1 font-mono text-xs" />
      )}
    </form>
  );
}

export function Submit({ children, tone = "primary" }: { children: ReactNode; tone?: "primary" | "danger" | "plain" }) {
  const { pending } = useFormStatus();
  const style = tone === "primary"
    ? "bg-slate-900 text-white"
    : tone === "danger" ? "bg-red-600 text-white shadow-sm hover:bg-red-700" : "border bg-white";
  return (
    <button disabled={pending} className={`inline-flex items-center justify-center gap-2 rounded-lg px-3.5 py-1.5 text-sm font-medium disabled:opacity-50 ${style}`}>
      {pending && <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden />}
      {pending ? "Working…" : children}
    </button>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-sm">
      <span className="text-xs font-medium text-slate-600">{label}</span>
      {children}
    </label>
  );
}

export const inputClass = "rounded-lg border px-2.5 py-1.5 text-sm shadow-xs";
