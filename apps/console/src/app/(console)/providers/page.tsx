import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { when } from "@/lib/format";
import { DeleteSetting, SettingForm, ToggleProvider } from "./forms";

export default function ProvidersPage() {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Flight providers</h1>
      <p className="max-w-3xl text-sm text-slate-600">
        A provider is used only if it is enabled globally and enabled for the request&apos;s channel (or a more specific
        scope). A <strong>disabled</strong> setting at any matching scope excludes it, including as a fallback.
        The most specific enabled scope sets its priority (lower first).
      </p>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
        <Providers />
      </Suspense>
    </div>
  );
}

async function Providers() {
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/admin/providers");
  if (error || !data) return <p className="text-sm text-red-600">You do not have access to provider configuration.</p>;
  return (
    <div className="flex flex-col gap-6">
      {data.map((p) => (
        <section key={p.id} className="rounded-xl border p-5 text-sm">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-lg font-semibold">{p.name} <span className="font-mono text-xs text-slate-500">{p.code} · {p.adapter}</span></h2>
              <div className="text-slate-600">
                {p.is_enabled ? "Enabled" : "Disabled"} globally · timeout {p.timeout_ms} ms ·{" "}
                24h: {p.calls_24h} calls, {p.success_rate_24h === null ? "—" : `${Math.round(p.success_rate_24h * 100)}% ok`},{" "}
                {p.avg_latency_ms_24h ?? "—"} ms avg {p.circuit_open && <strong className="text-red-600"> · circuit open</strong>}
              </div>
            </div>
            <ToggleProvider providerId={p.id} enabled={p.is_enabled} />
          </div>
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
          <SettingForm providerId={p.id} />
        </section>
      ))}
    </div>
  );
}
