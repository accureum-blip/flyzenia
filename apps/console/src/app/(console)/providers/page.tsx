import { serverApi, type Schemas } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { when } from "@/lib/format";
import { AddConnection, EditConnection, TestConnection } from "./connection-forms";
import { DeleteSetting, SettingForm, ToggleProvider } from "./forms";

export default function ProvidersPage() {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Flight API connections</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Every enabled connection is searched in parallel; results are merged and identical itineraries shown once
          (cheapest wins). Each offer remembers the connection it came from, and booking, ticketing and cancellation
          always go back to that connection.
        </p>
      </div>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
        <Providers />
      </Suspense>
    </div>
  );
}

function Chip({ tone, children }: { tone: "green" | "slate" | "amber" | "red" | "indigo"; children: React.ReactNode }) {
  const tones = {
    green: "bg-emerald-50 text-emerald-700 ring-emerald-200",
    slate: "bg-slate-100 text-slate-600 ring-slate-200",
    amber: "bg-amber-50 text-amber-800 ring-amber-200",
    red: "bg-red-50 text-red-700 ring-red-200",
    indigo: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  };
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${tones[tone]}`}>{children}</span>;
}

async function Providers() {
  const api = await serverApi();
  const [{ data, error }, adapters] = await Promise.all([
    api.GET("/v1/admin/providers"),
    api.GET("/v1/admin/providers/adapters"),
  ]);
  if (error || !data) return <p className="text-sm text-red-600">You do not have access to provider configuration.</p>;
  const catalogue = adapters.data ?? [];

  return (
    <div className="flex flex-col gap-6">
      <div className="grid gap-3 sm:grid-cols-3">
        <Stat label="Connections" value={data.length} />
        <Stat label="Enabled" value={data.filter((p) => p.is_enabled).length} />
        <Stat label="Calls (24h)" value={data.reduce((n, p) => n + p.calls_24h, 0)} />
      </div>

      {catalogue.length > 0 && (
        <details className="group rounded-xl border bg-white p-5 shadow-xs">
          <summary className="flex cursor-pointer list-none items-center justify-between">
            <span>
              <span className="text-base font-semibold">Add API connection</span>
              <span className="ml-2 text-sm text-slate-500">Connect another supplier account (e.g. XML.Agency or Duffel, test or live)</span>
            </span>
            <span className="rounded-lg bg-slate-900 px-3 py-1 text-sm font-medium text-white group-open:hidden">+ Add</span>
          </summary>
          <div className="mt-5"><AddConnection adapters={catalogue} /></div>
        </details>
      )}

      {data.map((p) => <ProviderCard key={p.id} p={p} adapter={catalogue.find((a) => a.key === p.adapter)} />)}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-xl border bg-white px-4 py-3 shadow-xs">
      <div className="text-xs font-medium text-slate-500">{label}</div>
      <div className="text-2xl font-semibold">{value}</div>
    </div>
  );
}

function ProviderCard({ p, adapter }: { p: Schemas["ProviderOut"]; adapter?: Schemas["AdapterOut"] }) {
  const conn = Object.entries(p.connection as Record<string, unknown>);
  const configurable = !!adapter && adapter.fields.length > 0;
  return (
    <section className="rounded-xl border bg-white p-5 text-sm shadow-xs">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-1.5">
          <h2 className="text-lg font-semibold">
            {p.name} <span className="font-mono text-xs font-normal text-slate-500">{p.code}</span>
          </h2>
          <div className="flex flex-wrap items-center gap-1.5">
            <Chip tone="indigo">{p.adapter_name}</Chip>
            <Chip tone={p.environment === "production" ? "amber" : "slate"}>
              {p.environment === "production" ? "Production" : "Test / sandbox"}
            </Chip>
            <Chip tone={p.is_enabled ? "green" : "slate"}>{p.is_enabled ? "Enabled" : "Disabled"}</Chip>
            {p.circuit_open && <Chip tone="red">Circuit open</Chip>}
          </div>
          <div className="text-xs text-slate-500">
            Timeout {p.timeout_ms} ms · 24h: {p.calls_24h} calls,{" "}
            {p.success_rate_24h === null ? "—" : `${Math.round(p.success_rate_24h * 100)}% ok`},{" "}
            {p.avg_latency_ms_24h ?? "—"} ms avg
          </div>
        </div>
        <div className="flex items-start gap-2">
          {configurable && <TestConnection providerId={p.id} />}
          <ToggleProvider providerId={p.id} enabled={p.is_enabled} />
        </div>
      </div>

      {configurable && (
        <div className="mt-4 rounded-lg bg-slate-50 p-3">
          <dl className="grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2 lg:grid-cols-3">
            {conn.map(([k, v]) => (
              <div key={k} className="flex gap-2">
                <dt className="text-slate-500">{adapter.fields.find((f) => f.key === k)?.label ?? k}</dt>
                <dd className="truncate font-mono">{String(v)}</dd>
              </div>
            ))}
            {adapter.fields.filter((f) => f.kind === "secret").map((f) => (
              <div key={f.key} className="flex gap-2">
                <dt className="text-slate-500">{f.label}</dt>
                <dd>{p.secrets_set.includes(f.key) ? "•••••••• set" : <span className="text-amber-700">not set</span>}</dd>
              </div>
            ))}
          </dl>
          <div className="mt-3 flex flex-wrap gap-4 text-xs">
            <details className="w-full">
              <summary className="cursor-pointer font-medium text-indigo-600">Edit connection / rotate credentials</summary>
              <div className="mt-3"><EditConnection provider={p} adapter={adapter} /></div>
            </details>
            {p.adapter === "duffel" && (
              <span className="w-full text-slate-600">
                Webhook URL for airline schedule changes (Duffel → Developers → Webhooks):{" "}
                <code className="rounded bg-slate-100 px-1.5 py-0.5">{(process.env.PUBLIC_API_URL ?? process.env.API_URL ?? "").replace(/\/$/, "")}/v1/webhooks/suppliers/{p.code}</code>
              </span>
            )}
            {p.adapter === "xml_agency" && (
              <Link href={`/providers/${p.id}/messages`} className="font-medium text-indigo-600 hover:underline">
                Supplier messages (schedule changes) →
              </Link>
            )}
          </div>
        </div>
      )}

      <h3 className="mt-5 text-xs font-semibold uppercase tracking-wide text-slate-500">Routing</h3>
      {p.settings.length === 0 && (
        <p className="mt-1 text-xs text-amber-700">Not routed to any channel yet: add a channel setting below to use it.</p>
      )}
      {p.settings.length > 0 && (
        <table className="my-3">
          <thead><tr className="text-left text-slate-500"><th className="pr-6">Scope</th><th className="pr-6">Value</th><th className="pr-6">State</th><th className="pr-6">Priority</th><th className="pr-6">Updated</th><th /></tr></thead>
          <tbody>
            {p.settings.map((s) => (
              <tr key={s.id} className="border-t">
                <td className="pr-6">{s.scope_type}</td><td className="pr-6 font-mono">{s.scope_value}</td>
                <td className={`pr-6 ${s.is_enabled ? "text-green-700" : "text-red-700"}`}>{s.is_enabled ? "enabled" : "disabled"}</td>
                <td className="pr-6">{s.priority}</td><td className="pr-6 text-slate-500">{when(s.updated_at)}</td>
                <td><DeleteSetting providerId={p.id} settingId={s.id} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="mt-2"><SettingForm providerId={p.id} /></div>
    </section>
  );
}
