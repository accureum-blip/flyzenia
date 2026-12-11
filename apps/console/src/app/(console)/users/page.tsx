import type { paths } from "@flyzenia/api-client";
import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { permissionCodes, requireMe } from "@/lib/session";
import { inviteStaff } from "./actions";
import { ACTOR, AccountStatus, RoleChip, UsersTabs } from "./ui";

type ListQuery = NonNullable<paths["/v1/admin/users"]["get"]["parameters"]["query"]>;
type Query = Record<string, string | string[] | undefined>;
const one = (q: Query, k: string) => (Array.isArray(q[k]) ? q[k]?.[0] : (q[k] as string | undefined)) || undefined;
const PAGE = 50;

export default function UsersPage({ searchParams }: PageProps<"/users">) {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Users &amp; roles</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Every account on the platform and the roles it holds, at platform, brand, partner, branch or team scope.
          Invite colleagues as staff, grant or revoke platform roles, and suspend access. Partner and brand teams
          manage their own members from their portals.
        </p>
      </div>
      <UsersTabs active="directory" />
      <Suspense><Invite /></Suspense>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
        <Directory searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Invite() {
  const me = await requireMe();
  const perms = permissionCodes(me);
  if (!perms.includes("users.manage") || !perms.includes("roles.assign")) return null;
  const api = await serverApi();
  const { data } = await api.GET("/v1/admin/roles");
  const mine = new Set(me.permissions.filter((p) => p.scope_type === "platform").map((p) => p.permission_code));
  const roles = (data?.roles ?? []).filter((r) => r.scope_type === "platform" && r.permissions.every((p) => mine.has(p)));
  return (
    <details className="rounded-xl border bg-white p-4 shadow-xs">
      <summary className="cursor-pointer text-sm font-medium">Invite a staff member</summary>
      <ActionForm action={inviteStaff} className="mt-3 flex flex-wrap items-end gap-3">
        <input type="hidden" name="action_key" value={newActionKey()} />
        <Field label="Name"><input name="full_name" required minLength={2} className={inputClass} /></Field>
        <Field label="Work email"><input name="email" type="email" required className={`${inputClass} w-64`} /></Field>
        <Field label="Role">
          <select name="role_code" required className={inputClass}>
            {roles.map((r) => <option key={r.code} value={r.code}>{r.name}</option>)}
          </select>
        </Field>
        <Submit>Send invitation</Submit>
        <p className="basis-full text-xs text-slate-500">
          They receive a one-time link to set a password, then set up two-factor authentication. You can only grant roles whose permissions you hold.
        </p>
      </ActionForm>
    </details>
  );
}

async function Directory({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const offset = Math.max(0, Number(one(q, "offset") ?? 0) || 0);
  const query: ListQuery = {
    q: one(q, "q") ?? null,
    actor_type: (one(q, "actor_type") ?? "platform_staff") === "all" ? null : ((one(q, "actor_type") ?? "platform_staff") as ListQuery["actor_type"]),
    status: (one(q, "status") ?? null) as ListQuery["status"],
    role: one(q, "role") ?? null,
    limit: PAGE, offset,
  };
  const api = await serverApi();
  const [{ data, error }, { data: catalogue }] = await Promise.all([
    api.GET("/v1/admin/users", { params: { query } }),
    api.GET("/v1/admin/roles"),
  ]);
  if (error || !data) return <p className="text-sm text-red-600">You do not have access to users.</p>;

  const actor = query.actor_type ?? "all";
  const link = (o: Record<string, string | number | null | undefined>) => {
    const base = { q: query.q, actor_type: actor, status: query.status, role: query.role, ...o };
    const p = new URLSearchParams(Object.entries(base).filter(([, v]) => v !== null && v !== undefined && v !== "").map(([k, v]) => [k, String(v)]));
    return `/users?${p}`;
  };
  const all = Object.values(data.counts).reduce((a, b) => a + b, 0);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap gap-2 text-sm">
        {[...Object.entries(ACTOR), ["all", "All accounts"] as const].map(([code, label]) => (
          <Link key={code} href={link({ actor_type: code, offset: null })}
                className={`rounded-full px-3 py-1 ring-1 ${actor === code ? "bg-slate-900 text-white ring-slate-900" : "bg-white text-slate-700 ring-slate-200 hover:bg-slate-50"}`}>
            {label} <span className={actor === code ? "text-slate-300" : "text-slate-400"}>{code === "all" ? all : (data.counts[code] ?? 0)}</span>
          </Link>
        ))}
      </div>

      <form className="flex flex-wrap gap-3 text-sm">
        <input type="hidden" name="actor_type" value={actor} />
        <input name="q" defaultValue={query.q ?? ""} placeholder="Name or email" className="w-72 rounded-lg border px-3 py-1.5" />
        <select name="status" defaultValue={query.status ?? ""} className="rounded-lg border px-3 py-1.5" aria-label="Status">
          <option value="">Any status</option>
          <option value="active">Active</option><option value="invited">Invited</option>
          <option value="suspended">Suspended</option><option value="closed">Closed</option>
        </select>
        <select name="role" defaultValue={query.role ?? ""} className="rounded-lg border px-3 py-1.5" aria-label="Role">
          <option value="">Any role</option>
          {(catalogue?.roles ?? []).map((r) => <option key={r.code} value={r.code}>{r.name}</option>)}
        </select>
        <button className="rounded-lg bg-slate-900 px-3 py-1.5 text-white">Filter</button>
      </form>

      {!data.items.length ? <p className="text-sm text-slate-500">No accounts match.</p> : (
        <>
          <p className="text-xs text-slate-500">{data.total} account{data.total === 1 ? "" : "s"}</p>
          <table className="text-sm">
            <thead>
              <tr className="text-left text-slate-500">
                <th className="pr-4">Name</th><th className="pr-4">Type</th><th className="pr-4">Organisation</th>
                <th className="pr-4">Roles</th><th className="pr-4">Status</th><th className="pr-4">2FA</th><th>Last sign-in</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((u) => (
                <tr key={u.id} className="border-t align-top">
                  <td className="py-1.5 pr-4">
                    <Link href={`/users/${u.id}`} className="font-medium text-indigo-600 hover:underline">{u.full_name ?? u.email}</Link>
                    <div className="text-xs text-slate-500">{u.email}</div>
                  </td>
                  <td className="pr-4 text-xs">{ACTOR[u.actor_type]?.replace(/s$/, "") ?? u.actor_type}</td>
                  <td className="pr-4 text-xs">{u.partner_name ?? u.tenant_name}</td>
                  <td className="pr-4">
                    <div className="flex max-w-md flex-wrap gap-1">
                      {u.roles.length ? u.roles.map((r) => <RoleChip key={r.assignment_id} name={r.role_name} scope={r.scope_label} />) : <span className="text-xs text-slate-400">—</span>}
                    </div>
                  </td>
                  <td className="pr-4"><AccountStatus status={u.status} /></td>
                  <td className="pr-4 text-xs">{u.mfa_enabled ? "On" : <span className="text-slate-400">Off</span>}</td>
                  <td className="text-slate-500">{u.last_sign_in_at ? when(u.last_sign_in_at) : "Never"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex gap-3 text-sm">
            {offset > 0 && <Link href={link({ offset: Math.max(0, offset - PAGE) })} className="text-indigo-600 hover:underline">← Previous</Link>}
            {offset + PAGE < data.total && <Link href={link({ offset: offset + PAGE })} className="text-indigo-600 hover:underline">Next →</Link>}
          </div>
        </>
      )}
    </div>
  );
}
