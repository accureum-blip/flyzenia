import Link from "next/link";
import { serverApi } from "@flyzenia/web-core/server";
import { Suspense, type ReactNode } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { grantRole, revokeRole, setAccountStatus } from "../actions";
import { ACTOR, AccountStatus, SCOPE } from "../ui";

export default function UserPage({ params, searchParams }: PageProps<"/users/[id]">) {
  return (
    <div className="flex flex-col gap-6 text-sm">
      <Link href="/users" className="font-medium text-indigo-600 hover:underline">← Users &amp; roles</Link>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}><User params={params} searchParams={searchParams} /></Suspense>
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (<><dt className="text-slate-500">{label}</dt><dd>{children}</dd></>);
}

async function User({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const [{ id }, sp] = await Promise.all([params, searchParams]);
  const api = await serverApi();
  const [{ data: u }, { data: me }] = await Promise.all([
    api.GET("/v1/admin/users/{user_id}", { params: { path: { user_id: id } } }),
    api.GET("/v1/me"),
  ]);
  if (!u) return <p className="text-red-600">User not found, or you do not have access.</p>;
  const canAssign = me?.permissions.some((p) => p.permission_code === "roles.assign") ?? false;
  const held = new Set(u.roles.map((r) => r.role_code));
  const grantable = u.assignable_roles.filter((r) => !held.has(r.code));

  return (
    <>
      {sp.invited && <p role="status" className="rounded-lg bg-emerald-50 px-3 py-2 text-emerald-700 ring-1 ring-emerald-200">Invitation sent to {u.email}.</p>}
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold">{u.full_name ?? u.email}</h1>
        <AccountStatus status={u.status} />
        <span className="text-slate-500">{ACTOR[u.actor_type]?.replace(/s$/, "")} · {u.partner_name ?? u.tenant_name}</span>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border bg-white p-5 shadow-xs">
          <h2 className="mb-3 font-semibold">Account</h2>
          <dl className="grid grid-cols-[9rem_1fr] gap-y-1.5">
            <Row label="Email">{u.email ?? "—"}</Row>
            <Row label="Phone">{u.phone ?? "—"}</Row>
            <Row label="Brand">{u.tenant_name}</Row>
            {u.partner_name && <Row label="Partner"><Link href={`/partners/${u.partner_id}`} className="text-indigo-600 hover:underline">{u.partner_name}</Link></Row>}
            <Row label="Two-factor">{u.mfa_enabled ? "Enabled" : <span className="text-amber-700">Not set up</span>}</Row>
            <Row label="Last sign-in">{u.last_sign_in_at ? when(u.last_sign_in_at) : "Never"}</Row>
            {u.invited_at && <Row label="Invited">{when(u.invited_at)}</Row>}
            <Row label="Email confirmed">{u.email_confirmed_at ? when(u.email_confirmed_at) : "No"}</Row>
            <Row label="Created">{when(u.created_at)}</Row>
          </dl>
          {u.can_manage && (
            <ActionForm action={setAccountStatus} className="mt-4 flex flex-col items-start gap-2">
              <input type="hidden" name="user_id" value={u.id} />
              <input type="hidden" name="active" value={u.status === "suspended" ? "true" : "false"} />
              <Submit tone={u.status === "suspended" ? "plain" : "danger"}>{u.status === "suspended" ? "Reactivate account" : "Suspend account"}</Submit>
              <p className="text-xs text-slate-500">
                {u.status === "suspended" ? "Restores sign-in and the roles below." : "Takes effect immediately: every permission stops working until reactivated."}
              </p>
            </ActionForm>
          )}
        </section>

        <section className="rounded-xl border bg-white p-5 shadow-xs">
          <h2 className="mb-3 font-semibold">Roles</h2>
          {!u.roles.length ? <p className="text-slate-500">No active roles.</p> : (
            <table className="w-full">
              <thead><tr className="text-left text-xs text-slate-500"><th className="pr-3">Role</th><th className="pr-3">Scope</th><th></th></tr></thead>
              <tbody>
                {u.roles.map((r) => (
                  <tr key={r.assignment_id} className="border-t">
                    <td className="py-1.5 pr-3 font-medium">{r.role_name}</td>
                    <td className="pr-3"><span className="text-xs text-slate-500">{SCOPE[r.scope_type]}</span> {r.scope_type !== "platform" && r.scope_label}</td>
                    <td className="text-right">
                      {canAssign && me?.id !== u.id && (
                        <ActionForm action={revokeRole} className="inline-flex flex-col items-end gap-1">
                          <input type="hidden" name="assignment_id" value={r.assignment_id} />
                          <Submit tone="plain">Revoke</Submit>
                        </ActionForm>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {grantable.length > 0 && me?.id !== u.id && (
            <ActionForm action={grantRole} className="mt-4 flex flex-wrap items-end gap-3 border-t pt-4">
              <input type="hidden" name="user_id" value={u.id} />
              <Field label="Grant a platform role">
                <select name="role_code" className={inputClass}>
                  {grantable.map((r) => <option key={r.code} value={r.code}>{r.name}</option>)}
                </select>
              </Field>
              <Submit>Grant</Submit>
            </ActionForm>
          )}
          {u.actor_type !== "platform_staff" && (
            <p className="mt-3 text-xs text-slate-500">Brand, partner, branch and team roles are managed from the brand or partner&apos;s own pages.</p>
          )}
        </section>
      </div>

      <section className="rounded-xl border bg-white p-5 shadow-xs">
        <h2 className="mb-3 font-semibold">Role history</h2>
        {!u.history.length ? <p className="text-slate-500">No role changes.</p> : (
          <table className="w-full">
            <thead><tr className="text-left text-xs text-slate-500"><th className="pr-3">Role</th><th className="pr-3">Scope</th><th className="pr-3">Granted</th><th>Revoked</th></tr></thead>
            <tbody>
              {u.history.map((h) => (
                <tr key={h.assignment_id} className={`border-t ${h.revoked_at ? "text-slate-400" : ""}`}>
                  <td className="py-1.5 pr-3">{h.role_name}</td>
                  <td className="pr-3">{h.scope_label}</td>
                  <td className="pr-3">{when(h.granted_at)}{h.granted_by_name && <span className="text-xs"> · by {h.granted_by_name}</span>}</td>
                  <td>{h.revoked_at ? <>{when(h.revoked_at)}{h.revoked_by_name && <span className="text-xs"> · by {h.revoked_by_name}</span>}</> : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="rounded-xl border bg-white p-5 shadow-xs">
        <h2 className="mb-3 font-semibold">Recent activity</h2>
        {!u.activity.length ? <p className="text-slate-500">Nothing recorded yet.</p> : (
          <ul className="flex flex-col gap-1.5">
            {u.activity.map((a) => (
              <li key={a.id} className="flex flex-wrap gap-2">
                <span className="w-40 shrink-0 text-slate-500">{when(a.occurred_at)}</span>
                <span className="font-mono text-xs">{a.action}</span>
                <span className="text-slate-500">{a.by_this_user ? "by this user" : a.actor_name ? `by ${a.actor_name}` : ""}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
