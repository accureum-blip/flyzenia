import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { SCOPE, UsersTabs } from "../ui";

export default function RolesPage() {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Users &amp; roles</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          The system roles and what each one may do. A role is granted at a scope: platform roles apply everywhere,
          brand roles to one white-label brand, and partner roles to one partner (or one of its branches or teams).
        </p>
      </div>
      <UsersTabs active="roles" />
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}><Catalogue /></Suspense>
    </div>
  );
}

async function Catalogue() {
  const api = await serverApi();
  const { data } = await api.GET("/v1/admin/roles");
  if (!data) return <p className="text-sm text-red-600">You do not have access to roles.</p>;
  const scopes = [...new Set(data.roles.map((r) => r.scope_type))];
  const describe = Object.fromEntries(data.permissions.map((p) => [p.code, p.description]));
  const categories = [...new Set(data.permissions.map((p) => p.category))];

  return (
    <div className="flex flex-col gap-8 text-sm">
      {scopes.map((scope) => (
        <section key={scope} className="flex flex-col gap-3">
          <h2 className="font-semibold">{SCOPE[scope] ?? scope} roles</h2>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {data.roles.filter((r) => r.scope_type === scope).map((r) => (
              <div key={r.id} className="flex flex-col gap-2 rounded-xl border bg-white p-4 shadow-xs">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="font-medium">{r.name}</span>
                  <Link href={`/users?actor_type=all&role=${r.code}`} className="text-xs text-indigo-600 hover:underline">
                    {r.active_assignments} holder{r.active_assignments === 1 ? "" : "s"}
                  </Link>
                </div>
                <code className="text-[11px] text-slate-400">{r.code}</code>
                <div className="flex flex-wrap gap-1">
                  {r.permissions.length === data.permissions.length
                    ? <span className="rounded bg-slate-900 px-1.5 py-0.5 text-[11px] text-white">Every permission</span>
                    : r.permissions.map((p) => (
                      <span key={p} title={describe[p]} className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-700">{p}</span>
                    ))}
                </div>
              </div>
            ))}
          </div>
        </section>
      ))}

      <section className="flex flex-col gap-3">
        <h2 className="font-semibold">Permissions</h2>
        <div className="grid gap-x-8 gap-y-4 md:grid-cols-2">
          {categories.map((c) => (
            <div key={c}>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">{c}</h3>
              <dl className="grid grid-cols-[13rem_1fr] gap-y-1">
                {data.permissions.filter((p) => p.category === c).map((p) => (
                  <div key={p.code} className="contents">
                    <dt className="font-mono text-xs">{p.code}</dt><dd className="text-slate-600">{p.description}</dd>
                  </div>
                ))}
              </dl>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
