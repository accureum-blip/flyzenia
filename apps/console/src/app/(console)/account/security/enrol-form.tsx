"use client";

import { useActionState } from "react";
import { inputClass } from "@/components/action-form";
import { type EnrolState, startEnrol } from "./actions";

export function EnrolForm() {
  const [state, action, pending] = useActionState<EnrolState, FormData>(startEnrol, {});
  if (state.ok) return <p role="status" className="text-sm text-green-700">{state.ok}</p>;
  return (
    <form action={action} className="flex max-w-md flex-col gap-3 text-sm">
      {state.factorId ? (
        <>
          <input type="hidden" name="step" value="verify" />
          <input type="hidden" name="factor_id" value={state.factorId} />
          <input type="hidden" name="qr_code" value={state.qrCode} />
          <input type="hidden" name="secret" value={state.secret} />
          <p>Scan this with Google Authenticator, 1Password, Authy or similar, then enter the code it shows.</p>
          {/* eslint-disable-next-line @next/next/no-img-element -- a data: URL SVG from Supabase */}
          <img src={state.qrCode} alt="QR code for your authenticator app" width={180} height={180} className="border" />
          <p className="text-xs text-slate-500">Can&apos;t scan? Enter this key: <code className="break-all">{state.secret}</code></p>
          <input name="code" required inputMode="numeric" autoComplete="one-time-code" placeholder="6-digit code" aria-label="Code" className={inputClass} />
          <button disabled={pending} className="self-start rounded-lg bg-slate-900 px-3 py-1.5 text-white disabled:opacity-50">Verify and turn on</button>
        </>
      ) : (
        <>
          <input type="hidden" name="step" value="start" />
          <button disabled={pending} className="self-start rounded-lg bg-slate-900 px-3 py-1.5 text-white disabled:opacity-50">Set up an authenticator app</button>
        </>
      )}
      {state.error && <p role="alert" className="text-red-600">{state.error}</p>}
    </form>
  );
}
