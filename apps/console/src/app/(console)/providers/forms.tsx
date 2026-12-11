"use client";

import { useActionState } from "react";
import { deleteSetting, toggleProvider, upsertSetting } from "./actions";

export function ToggleProvider({ providerId, enabled }: { providerId: string; enabled: boolean }) {
  const [state, action, pending] = useActionState(toggleProvider, {});
  return (
    <form action={action}>
      <input type="hidden" name="provider_id" value={providerId} />
      <input type="hidden" name="is_enabled" value={String(!enabled)} />
      <button disabled={pending} className="rounded-lg border px-3 py-1 text-xs">{enabled ? "Disable globally" : "Enable globally"}</button>
      {state.error && <span role="alert" className="ml-2 text-xs text-red-600">{state.error}</span>}
    </form>
  );
}

export function SettingForm({ providerId }: { providerId: string }) {
  const [state, action, pending] = useActionState(upsertSetting, {});
  const input = "rounded-lg border px-2 py-1";
  return (
    <form action={action} className="flex flex-wrap items-center gap-2 text-xs">
      <input type="hidden" name="provider_id" value={providerId} />
      <select name="scope_type" className={input} aria-label="Scope">
        <option value="channel">channel</option><option value="tenant">tenant</option>
        <option value="partner_type">partner type</option><option value="partner">partner</option>
        <option value="api_client">API client</option>
      </select>
      <input name="scope_value" required placeholder="b2c / tenant uuid / …" className={input} />
      <select name="is_enabled" className={input} aria-label="Enabled">
        <option value="true">enabled</option><option value="false">disabled</option>
      </select>
      <input name="priority" type="number" defaultValue={100} className={`${input} w-20`} aria-label="Priority" />
      <button disabled={pending} className="rounded-lg bg-slate-900 px-3 py-1 text-white">Save</button>
      {state.error && <span role="alert" className="text-red-600">{state.error}</span>}
    </form>
  );
}

export function DeleteSetting({ providerId, settingId }: { providerId: string; settingId: string }) {
  const [, action, pending] = useActionState(deleteSetting, {});
  return (
    <form action={action} className="inline">
      <input type="hidden" name="provider_id" value={providerId} />
      <input type="hidden" name="setting_id" value={settingId} />
      <button disabled={pending} className="text-red-600 underline">remove</button>
    </form>
  );
}
