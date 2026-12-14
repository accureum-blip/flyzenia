"use client";

import { useActionState } from "react";
import { changePassword, type FormResult, saveProfile } from "./actions";

const input = "w-full rounded-xl border px-3 py-2.5";

function Status({ state }: { state: FormResult }) {
  return (
    <p role="status" className="text-sm">
      {state.error && <span className="text-red-600">{state.error}</span>}
      {state.ok && <span className="text-emerald-700">{state.ok}</span>}
    </p>
  );
}

export function ProfileForm({ name, phone, email }: { name: string; phone: string; email: string }) {
  const [state, action, pending] = useActionState<FormResult, FormData>(saveProfile, {});
  return (
    <form action={action} className="card grid gap-4 p-6 sm:grid-cols-2">
      <h2 className="text-lg font-semibold text-slate-900 sm:col-span-2">Personal details</h2>
      <label className="flex flex-col gap-1 text-sm text-slate-600">Full name
        <input name="full_name" required minLength={2} maxLength={120} defaultValue={name} autoComplete="name" className={input} />
      </label>
      <label className="flex flex-col gap-1 text-sm text-slate-600">Mobile phone
        <input name="phone" type="tel" maxLength={30} defaultValue={phone} placeholder="+44 7700 900123" autoComplete="tel" className={input} />
      </label>
      <label className="flex flex-col gap-1 text-sm text-slate-600 sm:col-span-2">Email
        <input value={email} disabled className={`${input} bg-slate-50 text-slate-500`} />
        <span className="text-xs text-slate-400">Your sign-in email. Contact us to change it.</span>
      </label>
      <div className="flex items-center justify-between gap-3 sm:col-span-2">
        <Status state={state} />
        <button disabled={pending} className="rounded-full bg-brand px-6 py-2.5 font-semibold text-white disabled:opacity-50">Save details</button>
      </div>
    </form>
  );
}

export function PasswordForm() {
  const [state, action, pending] = useActionState<FormResult, FormData>(changePassword, {});
  return (
    <form action={action} className="card grid gap-4 p-6 sm:grid-cols-3">
      <h2 className="text-lg font-semibold text-slate-900 sm:col-span-3">Password</h2>
      <label className="flex flex-col gap-1 text-sm text-slate-600">Current password
        <input name="current_password" type="password" required autoComplete="current-password" className={input} />
      </label>
      <label className="flex flex-col gap-1 text-sm text-slate-600">New password
        <input name="new_password" type="password" required minLength={8} autoComplete="new-password" className={input} />
      </label>
      <label className="flex flex-col gap-1 text-sm text-slate-600">Repeat new password
        <input name="confirm" type="password" required minLength={8} autoComplete="new-password" className={input} />
      </label>
      <div className="flex items-center justify-between gap-3 sm:col-span-3">
        <Status state={state} />
        <button disabled={pending} className="rounded-full border border-slate-300 px-6 py-2.5 font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50">Change password</button>
      </div>
    </form>
  );
}
