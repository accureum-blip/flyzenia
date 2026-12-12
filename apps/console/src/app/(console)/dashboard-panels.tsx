import type { Schemas } from "@flyzenia/web-core/server";
import Link from "next/link";
import type { ReactNode } from "react";
import { money, StatusBadge, when } from "@/lib/format";

type Dashboard = Schemas["Dashboard"];
type Period = Schemas["Period"];

/** Categorical slots 1 and 2 of the validated chart palette (created, ticketed). */
const SERIES = { created: "#257de0", ticketed: "#f47230" } as const;
const card = "rounded-xl border bg-white p-5 shadow-xs";

function revenue(p: Period): string {
  return p.revenue.length ? p.revenue.map((m) => money(m.amount, m.currency)).join(" · ") : "—";
}

function Delta({ now, before }: { now: number; before: number }) {
  if (!before) return null;
  const pct = Math.round(((now - before) / before) * 100);
  return (
    <span className={`text-xs ${pct >= 0 ? "text-emerald-700" : "text-red-700"}`}>
      {pct >= 0 ? "▲" : "▼"} {Math.abs(pct)}% vs previous 30 days
    </span>
  );
}

function Stat({ label, value, sub, href }: { label: string; value: ReactNode; sub?: ReactNode; href?: string }) {
  const body = (
    <>
      <div className="text-xs font-medium uppercase tracking-wider text-slate-500">{label}</div>
      <div className="mt-1.5 text-2xl font-semibold text-slate-900">{value}</div>
      {sub && <div className="mt-1 text-xs text-slate-500">{sub}</div>}
    </>
  );
  return href
    ? <Link href={href} className={`${card} block transition hover:border-indigo-200 hover:shadow-md`}>{body}</Link>
    : <div className={card}>{body}</div>;
}

function Alert({ n, label, href, tone = "amber" }: { n: number; label: string; href: string; tone?: "amber" | "red" }) {
  if (!n) return null;
  const style = tone === "red" ? "border-red-200 bg-red-50 text-red-800" : "border-amber-200 bg-amber-50 text-amber-900";
  return (
    <Link href={href} className={`flex items-center gap-3 rounded-lg border px-3 py-2 text-sm hover:underline ${style}`}>
      <span className="grid h-6 min-w-6 place-items-center rounded-full bg-white/70 px-1.5 text-xs font-semibold" aria-hidden>{n}</span>
      <span><span className="sr-only">{n} </span>{label}</span>
    </Link>
  );
}

export function OperationsDashboard({ d }: { d: Dashboard }) {
  const b = d.bookings;
  const alerts: ReactNode[] = [];
  if (b) {
    alerts.push(
      <Alert key="sf" n={b.attention.supplier_failed} tone="red" label="bookings failed at the airline in the last 7 days" href="/bookings?status=supplier_failed" />,
      <Alert key="pf" n={b.attention.payment_failed} label="payments failed in the last 7 days" href="/bookings?status=payment_failed" />,
      <Alert key="pa" n={b.attention.pending_approval} label="corporate trips waiting for approval" href="/bookings?status=pending_approval" />,
      <Alert key="rd" n={b.attention.refunds_due} label="customer refunds pending or failed" href="/finance/payments" />,
    );
  }
  if (d.support) {
    alerts.push(
      <Alert key="so" n={d.support.overdue} tone="red" label="support tickets past their response target" href="/support?overdue=true" />,
      <Alert key="su" n={d.support.unassigned} label="open support tickets nobody is assigned to" href="/support?assigned=unassigned" />,
    );
  }
  if (d.partners) alerts.push(<Alert key="pr" n={d.partners.awaiting_review} label="partner applications to review" href="/partners?status=applied" />);
  if (d.finance) alerts.push(<Alert key="di" n={d.finance.open_disputes} label="chargebacks open" href="/finance/payments" />);
  const down = (d.providers ?? []).filter((p) => p.is_enabled && p.calls_24h > 0 && (p.success_rate ?? 1) < 0.9);
  down.forEach((p) => alerts.push(<Alert key={p.id} n={Math.round((1 - (p.success_rate ?? 0)) * 100)} tone="red" label={`% of calls to ${p.name} failed in the last 24 hours`} href="/providers/performance" />));
  const shown = alerts.filter((a) => a && (a as { props: { n: number } }).props.n);

  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-2">
        <h2 className="text-lg font-semibold">Needs attention</h2>
        {shown.length ? <div className="grid gap-2 md:grid-cols-2">{shown}</div>
          : <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">Nothing needs attention right now.</p>}
      </section>

      {b && (
        <>
          <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Bookings today" value={b.today.created} sub={`${b.today.ticketed} ticketed · ${b.today.cancelled} cancelled`} href="/bookings" />
            <Stat label="Bookings, 30 days" value={b.last_30_days.created} sub={<Delta now={b.last_30_days.created} before={b.previous_30_days.created} />} />
            <Stat label="Ticketed, 30 days" value={b.last_30_days.ticketed}
                  sub={b.last_30_days.created ? `${Math.round((b.last_30_days.ticketed / b.last_30_days.created) * 100)}% of bookings made` : undefined} />
            <Stat label="Ticketed sales, 30 days" value={<span className="text-lg">{revenue(b.last_30_days)}</span>} sub={<>7 days: {revenue(b.last_7_days)}</>} href="/reports" />
          </section>

          <section className={card}>
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="font-semibold">Bookings made and ticketed per day, last 30 days (UTC)</h2>
              <Legend />
            </div>
            <DailyChart days={b.daily} />
            <details className="mt-3 text-sm">
              <summary className="cursor-pointer text-xs text-slate-500">Show as a table</summary>
              <table className="mt-2 text-xs">
                <thead><tr className="text-left text-slate-500"><th className="pr-6">Day</th><th className="pr-6 text-right">Made</th><th className="text-right">Ticketed</th></tr></thead>
                <tbody>{b.daily.map((p) => <tr key={p.day} className="border-t"><td className="py-0.5 pr-6">{p.day}</td><td className="pr-6 text-right">{p.created}</td><td className="text-right">{p.ticketed}</td></tr>)}</tbody>
              </table>
            </details>
          </section>
        </>
      )}

      <div className="grid gap-6 xl:grid-cols-3">
        {b && (
          <section className={`${card} xl:col-span-2`}>
            <div className="mb-3 flex items-baseline justify-between">
              <h2 className="font-semibold">Latest bookings</h2>
              <Link href="/bookings" className="text-xs text-indigo-600 hover:underline">All bookings →</Link>
            </div>
            {!b.recent.length ? <p className="text-sm text-slate-500">No bookings yet.</p> : (
              <table className="w-full text-sm">
                <thead><tr className="text-left text-xs text-slate-500"><th className="pr-3">Reference</th><th className="pr-3">Status</th><th className="pr-3">Sold by</th><th className="pr-3 text-right">Total</th><th>Made</th></tr></thead>
                <tbody>
                  {b.recent.map((r) => (
                    <tr key={r.id} className="border-t">
                      <td className="py-1.5 pr-3"><Link href={`/bookings/${r.id}`} className="font-mono text-indigo-600 hover:underline">{r.reference}</Link></td>
                      <td className="pr-3"><StatusBadge status={r.status} /></td>
                      <td className="pr-3 text-xs">{r.partner_name ?? r.tenant_name} <span className="text-slate-400">· {r.sales_channel.replace("_", "-")}</span></td>
                      <td className="pr-3 text-right">{money(r.total_amount, r.currency)}</td>
                      <td className="text-slate-500">{when(r.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        )}

        <div className="flex flex-col gap-6">
          {b && b.by_channel.length > 0 && (
            <section className={card}>
              <h2 className="mb-2 font-semibold">By channel, 30 days</h2>
              <table className="w-full text-sm">
                <thead><tr className="text-left text-xs text-slate-500"><th>Channel</th><th className="text-right">Made</th><th className="text-right">Ticketed</th></tr></thead>
                <tbody>{b.by_channel.map((c) => <tr key={c.channel} className="border-t"><td className="py-1">{c.channel.replace("_", "-")}</td><td className="text-right">{c.created}</td><td className="text-right">{c.ticketed}</td></tr>)}</tbody>
              </table>
            </section>
          )}
          {d.support && (
            <section className={card}>
              <div className="mb-2 flex items-baseline justify-between"><h2 className="font-semibold">Support</h2><Link href="/support" className="text-xs text-indigo-600 hover:underline">Queue →</Link></div>
              <dl className="grid grid-cols-[1fr_auto] gap-y-1 text-sm">
                <dt className="text-slate-500">Open tickets</dt><dd className="text-right font-medium">{d.support.open}</dd>
                <dt className="text-slate-500">Urgent</dt><dd className="text-right">{d.support.urgent}</dd>
                <dt className="text-slate-500">Past response target</dt><dd className="text-right">{d.support.overdue}</dd>
                <dt className="text-slate-500">Unassigned</dt><dd className="text-right">{d.support.unassigned}</dd>
                <dt className="text-slate-500">Waiting on customer</dt><dd className="text-right">{d.support.waiting_on_requester}</dd>
              </dl>
            </section>
          )}
          {d.partners && (
            <section className={card}>
              <div className="mb-2 flex items-baseline justify-between"><h2 className="font-semibold">Partners</h2><Link href="/partners" className="text-xs text-indigo-600 hover:underline">Accounts →</Link></div>
              <dl className="grid grid-cols-[1fr_auto] gap-y-1 text-sm">
                <dt className="text-slate-500">Active</dt><dd className="text-right font-medium">{d.partners.active}</dd>
                <dt className="text-slate-500">Applications to review</dt><dd className="text-right">{d.partners.awaiting_review}</dd>
                <dt className="text-slate-500">Suspended</dt><dd className="text-right">{d.partners.suspended}</dd>
              </dl>
            </section>
          )}
          {d.finance && (
            <section className={card}>
              <div className="mb-2 flex items-baseline justify-between"><h2 className="font-semibold">Payments</h2><Link href="/finance/payments" className="text-xs text-indigo-600 hover:underline">Refunds &amp; chargebacks →</Link></div>
              <dl className="grid grid-cols-[1fr_auto] gap-y-1 text-sm">
                <dt className="text-slate-500">Open chargebacks</dt><dd className="text-right font-medium">{d.finance.open_disputes}{d.finance.disputed.length > 0 && <span className="ml-1 text-xs font-normal text-slate-500">({d.finance.disputed.map((m) => money(m.amount, m.currency)).join(", ")})</span>}</dd>
                <dt className="text-slate-500">Refunds in progress</dt><dd className="text-right">{d.finance.refunds_pending}</dd>
                <dt className="text-slate-500">Refunds failed, 30 days</dt><dd className="text-right">{d.finance.refunds_failed}</dd>
              </dl>
            </section>
          )}
        </div>
      </div>

      {d.providers && d.providers.length > 0 && (
        <section className={card}>
          <div className="mb-3 flex items-baseline justify-between"><h2 className="font-semibold">Flight providers, last 24 hours</h2><Link href="/providers/performance" className="text-xs text-indigo-600 hover:underline">Performance →</Link></div>
          <table className="w-full text-sm">
            <thead><tr className="text-left text-xs text-slate-500"><th className="pr-3">Provider</th><th className="pr-3">State</th><th className="pr-3 text-right">Calls</th><th className="pr-3 text-right">Succeeded</th><th className="pr-3 text-right">Avg. response</th><th>Last error</th></tr></thead>
            <tbody>
              {d.providers.map((p) => (
                <tr key={p.id} className="border-t">
                  <td className="py-1.5 pr-3 font-medium">{p.name}</td>
                  <td className="pr-3 text-xs">{p.is_enabled ? "Enabled" : <span className="text-slate-400">Disabled</span>}</td>
                  <td className="pr-3 text-right">{p.calls_24h}</td>
                  <td className={`pr-3 text-right ${p.success_rate !== null && p.success_rate < 0.9 ? "font-medium text-red-700" : ""}`}>
                    {p.success_rate === null ? "—" : `${(p.success_rate * 100).toFixed(1)}%`}{p.success_rate !== null && p.success_rate < 0.9 && " ⚠"}
                  </td>
                  <td className="pr-3 text-right">{p.avg_latency_ms === null ? "—" : `${p.avg_latency_ms} ms`}</td>
                  <td className="text-slate-500">{p.last_error_at ? when(p.last_error_at) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      <p className="text-xs text-slate-400">Figures as of {when(d.generated_at)}. Refresh the page to update.</p>
    </div>
  );
}

function Legend() {
  return (
    <div className="flex gap-4 text-xs text-slate-600">
      {(["created", "ticketed"] as const).map((k) => (
        <span key={k} className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm" style={{ background: SERIES[k] }} aria-hidden />
          {k === "created" ? "Bookings made" : "Ticketed"}
        </span>
      ))}
    </div>
  );
}

/** Grouped bars per day; each day has a full-height hover target with a tooltip. */
function DailyChart({ days }: { days: Schemas["DayPoint"][] }) {
  const W = 900, H = 200, L = 32, B = 22, T = 8;
  const max = Math.max(1, ...days.map((d) => Math.max(d.created, d.ticketed)));
  const step = niceStep(max);
  const top = Math.ceil(max / step) * step;
  const slot = (W - L) / days.length;
  const bar = Math.max(3, Math.min(10, (slot - 6) / 2));
  const y = (v: number) => T + (H - T - B) * (1 - v / top);
  const ticks = Array.from({ length: Math.floor(top / step) + 1 }, (_, i) => i * step);
  const rounded = (x: number, v: number) => {
    const h = y(0) - y(v);
    if (h <= 0) return null;
    const r = Math.min(4, h, bar / 2);
    const yt = y(v);
    return `M${x},${y(0)} V${yt + r} Q${x},${yt} ${x + r},${yt} H${x + bar - r} Q${x + bar},${yt} ${x + bar},${yt + r} V${y(0)} Z`;
  };
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label="Bookings made and ticketed per day over the last 30 days">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={L} x2={W} y1={y(t)} y2={y(t)} stroke="#e2e8f0" strokeWidth={1} />
          <text x={L - 6} y={y(t) + 3.5} textAnchor="end" fontSize={10} fill="#64748b">{t}</text>
        </g>
      ))}
      {days.map((d, i) => {
        const x0 = L + i * slot + (slot - (bar * 2 + 2)) / 2;
        const made = rounded(x0, d.created), done = rounded(x0 + bar + 2, d.ticketed);
        const label = new Date(`${d.day}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
        return (
          <g key={d.day} className="group">
            <rect x={L + i * slot} y={T} width={slot} height={H - T - B} fill="transparent" className="group-hover:fill-slate-100" />
            {made && <path d={made} fill={SERIES.created} />}
            {done && <path d={done} fill={SERIES.ticketed} />}
            {(i % 5 === 0 || i === days.length - 1) && <text x={L + i * slot + slot / 2} y={H - 6} textAnchor="middle" fontSize={10} fill="#64748b">{label}</text>}
            <title>{`${label}: ${d.created} made, ${d.ticketed} ticketed`}</title>
          </g>
        );
      })}
      <line x1={L} x2={W} y1={y(0)} y2={y(0)} stroke="#94a3b8" strokeWidth={1} />
    </svg>
  );
}

function niceStep(max: number): number {
  const raw = max / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  return Math.max(1, [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? mag * 10);
}
