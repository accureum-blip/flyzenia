"use client";

import type { Schemas } from "@flyzenia/web-core/server";
import { useRef, useState } from "react";
import { ActionForm, Field, Submit, inputClass } from "@/components/action-form";
import { createConnection, testConnection, updateConnection } from "./actions";

type Adapter = Schemas["AdapterOut"];
type Provider = Schemas["ProviderOut"];
type AdapterField = Schemas["AdapterFieldOut"];

const CHANNELS = [
  { value: "b2c", label: "B2C storefront" },
  { value: "b2b", label: "B2B agents" },
  { value: "white_label", label: "White-label" },
  { value: "api", label: "API clients" },
] as const;

function FieldInput({ field, value, secretSet }: { field: AdapterField; value?: string; secretSet?: boolean }) {
  const name = `v_${field.key}`;
  const label = `${field.label}${field.required && !secretSet ? " *" : ""}`;
  let input;
  if (field.kind === "select") {
    input = (
      <select name={name} defaultValue={value ?? field.default ?? ""} className={inputClass} required={field.required}>
        {!field.required && <option value="">—</option>}
        {field.options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    );
  } else if (field.kind === "secret") {
    input = (
      <input name={name} type="password" autoComplete="new-password" className={`${inputClass} font-mono`}
             placeholder={secretSet ? "•••••••• stored — leave blank to keep" : ""}
             required={field.required && !secretSet} />
    );
  } else {
    input = (
      <input name={name} type={field.kind === "number" ? "number" : field.kind === "url" ? "url" : "text"}
             defaultValue={value ?? field.default ?? ""} required={field.required}
             className={`${inputClass} ${field.kind === "url" ? "font-mono" : ""}`} />
    );
  }
  return (
    <Field label={label}>
      {input}
      {field.help && <span className="text-[11px] text-slate-500">{field.help}</span>}
    </Field>
  );
}

/** Fill the form's `v_` inputs with an adapter's public sandbox values. */
function fillSandbox(form: HTMLFormElement | null, defaults: Record<string, string>) {
  if (!form) return;
  for (const [key, value] of Object.entries(defaults)) {
    const el = form.elements.namedItem(`v_${key}`);
    if (el instanceof HTMLInputElement || el instanceof HTMLSelectElement) el.value = value;
  }
}

export function AddConnection({ adapters }: { adapters: Adapter[] }) {
  const configurable = adapters.filter((a) => a.fields.length > 0);
  const [key, setKey] = useState(configurable[0]?.key ?? "");
  const wrapper = useRef<HTMLDivElement>(null);
  const adapter = adapters.find((a) => a.key === key);
  if (!adapter) return null;
  const secretKeys = adapter.fields.filter((f) => f.kind === "secret").map((f) => f.key);
  const hasSandbox = Object.keys(adapter.test_defaults).length > 0;

  return (
    <div ref={wrapper}>
      <ActionForm action={createConnection} className="flex flex-col gap-4">
        <input type="hidden" name="secret_keys" value={secretKeys.join(",")} />
        <div className="grid gap-3 md:grid-cols-3">
          <Field label="API type *">
            <select name="adapter" value={key} onChange={(e) => setKey(e.target.value)} className={inputClass}>
              {configurable.map((a) => <option key={a.key} value={a.key}>{a.name}</option>)}
            </select>
          </Field>
          <Field label="Display name *">
            <input name="name" required minLength={2} placeholder="XML.Agency — Europe" className={inputClass} />
          </Field>
          <Field label="Code * (a–z, 0–9, _)">
            <input name="code" required pattern="[a-z0-9_]{2,40}" placeholder="xml_agency_eu" className={`${inputClass} font-mono`} />
          </Field>
        </div>
        <p className="text-xs text-slate-500">{adapter.description}</p>

        <div className="rounded-xl border border-dashed bg-slate-50/60 p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold">Connection &amp; credentials</h3>
            {hasSandbox && (
              <button type="button" className="rounded-lg border bg-white px-2.5 py-1 text-xs font-medium hover:bg-slate-50"
                      onClick={() => fillSandbox(wrapper.current?.querySelector("form") ?? null, adapter.test_defaults)}>
                Use public sandbox values
              </button>
            )}
          </div>
          <div key={adapter.key} className="grid gap-3 md:grid-cols-3">
            {adapter.fields.map((f) => <FieldInput key={f.key} field={f} />)}
          </div>
          <p className="mt-3 text-[11px] text-slate-500">
            Secrets are encrypted before they are stored and are never shown again.
          </p>
        </div>

        <div className="grid gap-3 md:grid-cols-3">
          <Field label="Environment">
            <select name="environment" defaultValue="test" className={inputClass}>
              <option value="test">Test / sandbox</option>
              <option value="production">Production</option>
            </select>
          </Field>
          <Field label="Timeout (ms)">
            <input name="timeout_ms" type="number" min={500} max={60000} defaultValue={20000} className={inputClass} />
          </Field>
          <fieldset className="flex flex-col gap-1 text-sm">
            <legend className="mb-1 text-xs font-medium text-slate-600">Route these channels to it</legend>
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              {CHANNELS.map((c) => (
                <label key={c.value} className="flex items-center gap-1.5 text-xs">
                  <input type="checkbox" name="channels" value={c.value} /> {c.label}
                </label>
              ))}
            </div>
          </fieldset>
        </div>
        <div className="flex items-center gap-4">
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" name="is_enabled" /> Enable now</label>
          <Submit>Add connection</Submit>
        </div>
      </ActionForm>
    </div>
  );
}

export function EditConnection({ provider, adapter }: { provider: Provider; adapter: Adapter }) {
  const secretKeys = adapter.fields.filter((f) => f.kind === "secret").map((f) => f.key);
  const conn = provider.connection as Record<string, string | number | undefined>;
  return (
    <ActionForm action={updateConnection} className="flex flex-col gap-3">
      <input type="hidden" name="provider_id" value={provider.id} />
      <input type="hidden" name="secret_keys" value={secretKeys.join(",")} />
      <div className="grid gap-3 md:grid-cols-3">
        <Field label="Display name">
          <input name="name" defaultValue={provider.name} className={inputClass} />
        </Field>
        <Field label="Environment">
          <select name="environment" defaultValue={provider.environment} className={inputClass}>
            <option value="test">Test / sandbox</option>
            <option value="production">Production</option>
          </select>
        </Field>
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        {adapter.fields.map((f) => (
          <FieldInput key={f.key} field={f} value={conn[f.key] === undefined ? "" : String(conn[f.key])}
                      secretSet={provider.secrets_set.includes(f.key)} />
        ))}
      </div>
      <p className="text-[11px] text-slate-500">
        Credentials are stored per environment: switching to production needs the production password.
      </p>
      <div><Submit>Save connection</Submit></div>
    </ActionForm>
  );
}

export function TestConnection({ providerId }: { providerId: string }) {
  return (
    <ActionForm action={testConnection} className="flex flex-col items-end gap-2">
      <input type="hidden" name="provider_id" value={providerId} />
      <Submit tone="plain">Test connection</Submit>
    </ActionForm>
  );
}
