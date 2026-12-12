"use client";

import { useActionState } from "react";
import { addTraveller, removeTraveller, type TravellerState } from "./actions";

const input = "rounded-lg border px-3 py-2 w-full";

export function AddTravellerForm() {
  const [state, action, pending] = useActionState<TravellerState, FormData>(addTraveller, {});
  return (
    <form action={action} className="grid gap-3 card p-5 md:grid-cols-4">
      <h2 className="font-semibold md:col-span-4">Add a traveller</h2>
      <select name="title" className={input} aria-label="Title" defaultValue="">
        <option value="">Title</option><option value="mr">Mr</option><option value="ms">Ms</option>
        <option value="mrs">Mrs</option><option value="mx">Mx</option><option value="dr">Dr</option>
        <option value="miss">Miss</option><option value="mstr">Master</option>
      </select>
      <input name="given_name" required placeholder="Given names (as on passport)" className={input} />
      <input name="family_name" required placeholder="Family name" className={input} />
      <select name="gender" className={input} aria-label="Gender" defaultValue="unspecified">
        <option value="unspecified">Gender</option><option value="female">Female</option><option value="male">Male</option>
      </select>
      <label className="text-xs text-slate-500">Date of birth
        <input name="date_of_birth" type="date" className={input} />
      </label>
      <label className="text-xs text-slate-500">Passport number
        <input name="document_number" placeholder="Optional" className={input} />
      </label>
      <label className="text-xs text-slate-500">Passport expiry
        <input name="document_expiry" type="date" className={input} />
      </label>
      <label className="text-xs text-slate-500">Nationality (2 letters)
        <input name="nationality" maxLength={2} placeholder="GB" className={`${input} uppercase`} />
      </label>
      <div className="flex items-center justify-between gap-3 md:col-span-4">
        <p className="text-sm" role="status">
          {state.error && <span className="text-red-600">{state.error}</span>}
          {state.ok && <span className="text-emerald-700">{state.ok}</span>}
        </p>
        <button disabled={pending} className="rounded-lg bg-brand px-5 py-2 font-medium text-white disabled:opacity-50">
          {pending ? "Saving…" : "Save traveller"}
        </button>
      </div>
    </form>
  );
}

export function RemoveTravellerButton({ id, name }: { id: string; name: string }) {
  const [state, action, pending] = useActionState<TravellerState, FormData>(removeTraveller, {});
  return (
    <form action={action} className="flex flex-col items-end gap-1">
      <input type="hidden" name="traveller_id" value={id} />
      <button disabled={pending} aria-label={`Remove ${name}`}
              className="rounded-full border px-3 py-1 text-sm text-slate-600 hover:bg-slate-50 disabled:opacity-50">
        {pending ? "Removing…" : "Remove"}
      </button>
      {state.error && <span className="text-xs text-red-600">{state.error}</span>}
    </form>
  );
}
