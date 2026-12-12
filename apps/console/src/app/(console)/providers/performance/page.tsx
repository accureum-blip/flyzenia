import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { Loading } from "../../desk/ui";
import { refreshScores, setRoutingMode } from "../actions";

const TONE: Record<string, string> = {
  healthy: "bg-green-100 text-green-800", degraded: "bg-amber-100 text-amber-800",
  paused: "bg-red-100 text-red-800", unknown: "bg-gray-100 text-gray-700",
};
const pct = (v: string | null | undefined) => (v == null ? "—" : `${(Number(v) * 100).toFixed(1)}%`);

export default function PerformancePage() {
  return (
    <div className="flex flex-col gap-6">
      <header>
        <Link href="/providers" className="text-sm text-indigo-600 hover:underline">← Flight providers</Link>
        <h1 className="text-2xl font-semibold">Provider performance</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Scores come from every supplier call in the window: availability (technical failures count against a
          provider; a supplier refusing a sold-out fare does not) and p95 latency against the target. In{" "}
          <strong>performance</strong> mode, paused providers are skipped (unless none would be left) and the rest are
          ranked by status and score; identical itineraries from several providers are shown once, from the cheapest
          and then the best-ranked. Enable/disable settings always win. In <strong>priority</strong> mode scores are
          informational only.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Performance /></Suspense>
    </div>
  );
}

async function Performance() {
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/admin/providers/performance");
  if (!data) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const s = data.settings;
  return (
    <>
      <table className="text-sm">
        <thead>
          <tr className="text-left text-slate-500"><th className="pr-4">Provider</th><th className="pr-4">Status</th><th className="pr-4 text-right">Score</th><th className="pr-4 text-right">Calls</th><th className="pr-4 text-right">Availability</th><th className="pr-4 text-right">Search</th><th className="pr-4 text-right">Book</th><th className="pr-4 text-right">p95 latency</th><th className="pr-4 text-right" title="Of itineraries another provider also offered, the share this one was cheapest for">Price wins</th><th className="pr-4 text-right" title="Searches per booking">Look-to-book</th><th className="pr-4">Computed</th></tr>
        </thead>
        <tbody>
          {data.scores.map((p) => (
            <tr key={p.provider_id} className="border-t">
              <td className="py-1.5 pr-4">{p.name} <span className="font-mono text-xs text-slate-500">{p.code}</span>{!p.is_enabled && <span className="text-xs text-slate-500"> (disabled)</span>}</td>
              <td className="pr-4"><span className={`rounded-lg px-1.5 py-0.5 text-xs ${TONE[p.status] ?? ""}`}>{p.status}</span></td>
              <td className="pr-4 text-right">{p.score ?? "—"}</td>
              <td className="pr-4 text-right">{p.calls}</td>
              <td className="pr-4 text-right">{pct(p.success_rate)}</td>
              <td className="pr-4 text-right">{pct(p.search_success)} <span className="text-slate-400">({p.search_calls})</span></td>
              <td className="pr-4 text-right">{pct(p.book_success)} <span className="text-slate-400">({p.book_calls})</span></td>
              <td className="pr-4 text-right">{p.p95_latency_ms === null ? "—" : `${p.p95_latency_ms} ms`}</td>
              <td className="pr-4 text-right">{pct(p.price_win_rate)} <span className="text-slate-400">({p.price_wins}/{p.contested_offers})</span></td>
              <td className="pr-4 text-right">{p.look_to_book === null || p.look_to_book === undefined ? "—" : `${p.look_to_book}:1`}</td>
              <td className="pr-4 text-slate-500">{p.computed_at ? when(p.computed_at) : "never"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <ActionForm action={refreshScores}><Submit tone="plain">Recompute now</Submit></ActionForm>
      <section>
        <h2 className="mb-2 font-semibold">Routing mode</h2>
        <ActionForm action={setRoutingMode} className="grid max-w-3xl grid-cols-3 gap-3">
          <Field label="Mode">
            <select name="mode" defaultValue={s.mode} className={inputClass}>
              <option value="priority">priority (configured order)</option>
              <option value="performance">performance (scores)</option>
            </select>
          </Field>
          <Field label="Window (minutes)"><input name="window_minutes" type="number" min={5} max={1440} defaultValue={s.window_minutes} className={inputClass} /></Field>
          <Field label="Minimum calls to score"><input name="min_calls" type="number" min={1} defaultValue={s.min_calls} className={inputClass} /></Field>
          <Field label="Pause below availability"><input name="pause_below" type="number" step="0.01" min={0} max={1} defaultValue={s.pause_below} className={inputClass} /></Field>
          <Field label="Degraded below availability"><input name="degraded_below" type="number" step="0.01" min={0} max={1} defaultValue={s.degraded_below} className={inputClass} /></Field>
          <Field label="Latency target (ms)"><input name="latency_target_ms" type="number" min={100} defaultValue={s.latency_target_ms} className={inputClass} /></Field>
          <div className="col-span-3 flex items-center gap-3"><Submit>Save</Submit><span className="text-xs text-slate-500">Last changed {when(s.updated_at)}</span></div>
        </ActionForm>
      </section>
    </>
  );
}
