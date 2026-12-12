import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { money, when } from "@/lib/format";

export default function PartnerCorporatePage({ params }: PageProps<"/partners/[id]/corporate">) {
  return (
    <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
      <Corporate params={params} />
    </Suspense>
  );
}

const TRIGGER: Record<string, string> = { always: "every trip", out_of_policy: "out of policy", amount_over: "over" };

async function Corporate({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const { data: v, error, response } = await api.GET("/v1/admin/partners/{partner_id}/corporate", { params: { path: { partner_id: id } } });
  if (response.status === 404) notFound();
  if (!v) {
    return (
      <p className="text-sm text-red-600">
        {response.status === 422 ? "This partner is not a corporate customer." : (error as { detail?: string } | undefined)?.detail ?? "You do not have access to partner accounts."}
      </p>
    );
  }
  const c = v.currency;
  return (
    <div className="flex flex-col gap-8 text-sm">
      <header className="flex flex-col gap-2">
        <Link href={`/partners/${v.partner_id}`} className="font-medium text-indigo-600 hover:underline">← {v.company_name}</Link>
        <h1 className="text-2xl font-semibold">{v.company_name}: corporate travel set-up</h1>
        <p className="text-slate-600">
          Read-only. The company&apos;s travel managers change these under Corporate → Policies &amp; set-up. Amounts in {c} ·{" "}
          {v.employees_active} active travellers{v.employees_inactive > 0 && `, ${v.employees_inactive} inactive`} ·{" "}
          <Link href={`/partners/${v.partner_id}/activity`} className="font-medium text-indigo-600 hover:underline">Partner activity</Link>
        </p>
      </header>

      <section>
        <h2 className="mb-2 font-semibold">Travel policies</h2>
        <ul className="flex max-w-4xl flex-col gap-1">
          {v.policies.map((p) => (
            <li key={p.id}>
              <span className="font-medium">{p.name}</span>{p.is_default && " (default)"}{p.status !== "active" && ` · ${p.status}`}
              <span className="text-slate-500"> · up to {p.max_cabin.replaceAll("_", " ")}
                {p.long_haul_minutes ? `, ${(p.long_haul_max_cabin ?? "").replaceAll("_", " ")} from ${p.long_haul_minutes / 60} h` : ""}
                {p.max_fare_amount ? ` · max ${money(p.max_fare_amount, p.currency)}` : ""}
                {p.min_advance_days ? ` · ${p.min_advance_days} days ahead` : ""}
                {p.refundable_only ? " · refundable only" : ""}
                {p.blocked_carriers.length ? ` · not ${p.blocked_carriers.join(", ")}` : ""}</span>
            </li>
          ))}
        </ul>
      </section>

      <section>
        <h2 className="mb-2 font-semibold">Approval rules</h2>
        {v.approval_rules.length === 0 ? <p className="text-slate-500">No approval needed for any trip.</p> : (
          <table className="w-full max-w-4xl">
            <thead className="text-left text-xs text-slate-500"><tr><th className="py-1 pr-4">Rule</th><th className="pr-4">When</th><th className="pr-4">Department</th><th>Approver</th></tr></thead>
            <tbody>
              {v.approval_rules.map((r) => (
                <tr key={r.id} className="border-t">
                  <td className="py-1.5 pr-4 font-medium">{r.name}{r.status !== "active" && <span className="text-slate-500"> · {r.status}</span>}</td>
                  <td className="pr-4">{TRIGGER[r.trigger] ?? r.trigger}{r.amount_threshold != null && ` ${money(r.amount_threshold, r.currency)}`}</td>
                  <td className="pr-4">{r.department_name ?? "All"}</td>
                  <td>{r.approver_name ?? r.approver.replaceAll("_", " ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <div className="grid gap-8 lg:grid-cols-2">
        <section>
          <h2 className="mb-2 font-semibold">Departments</h2>
          <ul className="flex flex-col gap-1">
            {v.departments.map((d) => (
              <li key={d.id}>
                <span className="font-medium">{d.name}</span>{d.status !== "active" && ` · ${d.status}`}
                <span className="text-slate-500"> · {d.employee_count} people · {d.cost_centre_code ?? "no cost centre"} · {d.policy_name ?? "default policy"} · line manager {d.approver_name ?? "—"}</span>
              </li>
            ))}
          </ul>
        </section>
        <section>
          <h2 className="mb-2 font-semibold">Cost centres</h2>
          <ul className="flex flex-col gap-1">
            {v.cost_centres.map((cc) => (
              <li key={cc.id}><span className="font-mono">{cc.code}</span> {cc.name}{cc.status !== "active" && <span className="text-slate-500"> · {cc.status}</span>}</li>
            ))}
          </ul>
        </section>
      </div>

      <section>
        <h2 className="mb-2 font-semibold">Waiting for approval ({v.pending_approvals.length})</h2>
        {v.pending_approvals.length === 0 ? <p className="text-slate-500">Nothing waiting.</p> : (
          <table className="w-full max-w-5xl">
            <thead className="text-left text-xs text-slate-500"><tr><th className="py-1 pr-4">Trip</th><th className="pr-4">Traveller</th><th className="pr-4">Approver</th><th className="pr-4">Policy</th><th className="pr-4 text-right">Total</th><th>Decide by</th></tr></thead>
            <tbody>
              {v.pending_approvals.map((a) => (
                <tr key={a.id} className="border-t">
                  <td className="py-1.5 pr-4 font-mono">{a.booking_reference}</td>
                  <td className="pr-4">{a.employee_name}</td>
                  <td className="pr-4">{a.approver_name ?? "any approver"}</td>
                  <td className="pr-4">{a.in_policy ? "in policy" : <span className="text-amber-700">out of policy</span>}</td>
                  <td className="pr-4 text-right tabular-nums">{money(a.total_amount, a.currency)}</td>
                  <td>{when(a.expires_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <div className="grid gap-8 lg:grid-cols-2">
        <section>
          <h2 className="mb-2 font-semibold">People who can sign in</h2>
          <ul className="flex flex-col gap-1">
            {v.users.map((u) => (
              <li key={u.user_id}>{u.name} <span className="text-slate-500">· {u.email}{u.can_approve && " · approver"}</span></li>
            ))}
          </ul>
        </section>
        <section>
          <h2 className="mb-2 font-semibold">Approval cover</h2>
          {v.delegations.length === 0 ? <p className="text-slate-500">No one is covering for an approver.</p> : (
            <ul className="flex flex-col gap-1">
              {v.delegations.map((d) => (
                <li key={d.id}>
                  {d.delegate_name} covers {d.delegator_name}
                  <span className="text-slate-500"> · {when(d.starts_at)} – {when(d.ends_at)}{d.note && ` · ${d.note}`}{!d.active && " · upcoming"}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
