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
      {state.error && <p role="alert" className="text-xs text-red-600">{state.error}</p>}
      {state.ok && <p role="status" className="text-xs text-green-700">{state.ok}</p>}
      {state.secret && (
        <div className="flex flex-col gap-1 rounded border border-amber-300 bg-amber-50 p-2 text-xs">
          <span className="font-medium text-amber-900">Copy it now: it is shown only once.</span>
          <input readOnly value={state.secret} aria-label="Secret" onFocus={(e) => e.currentTarget.select()}
                 className="w-full rounded border bg-white px-2 py-1 font-mono" />
        </div>
      )}
      {state.link && (
        <input readOnly value={state.link} aria-label="Link" onFocus={(e) => e.currentTarget.select()}
               className="w-full rounded border bg-gray-50 px-2 py-1 font-mono text-xs" />
      )}
    </form>
  );
}

export function Submit({ children, tone = "primary" }: { children: ReactNode; tone?: "primary" | "danger" | "plain" }) {
  const { pending } = useFormStatus();
  const style = tone === "primary" ? "bg-slate-900 text-white" : tone === "danger" ? "bg-red-700 text-white" : "border";
  return (
    <button disabled={pending} className={`rounded px-3 py-1.5 text-sm disabled:opacity-50 ${style}`}>
      {pending ? "Working…" : children}
    </button>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-sm">
      <span className="text-gray-600">{label}</span>
      {children}
    </label>
  );
}

export const inputClass = "rounded border px-2 py-1.5 text-sm";
