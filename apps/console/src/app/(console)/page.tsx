import { visibleNavigation } from "@flyzenia/web-core/navigation";
import Link from "next/link";
import { Suspense } from "react";
import { serverApi } from "@flyzenia/web-core/server";
import { NavIcon } from "@/components/console-nav";
import { permissionCodes, requireMe } from "@/lib/session";
import { OperationsDashboard } from "./dashboard-panels";

export default function DashboardPage() {
  return (
    <Suspense fallback={<DashboardSkeleton />}>
      <Overview />
    </Suspense>
  );
}

function DashboardSkeleton() {
  return (
    <div className="flex flex-col gap-6">
      <div className="h-36 animate-pulse rounded-2xl bg-slate-100" />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }, (_, i) => <div key={i} className="h-24 animate-pulse rounded-xl bg-slate-100" />)}
      </div>
    </div>
  );
}

async function Overview() {
  const me = await requireMe();
  const staff = me.actor_type === "platform_staff";
  const ops = staff ? (await (await serverApi()).GET("/v1/admin/dashboard")).data : undefined;
  const firstName = (me.full_name ?? me.email ?? "there").split(/[\s@]/)[0];
  const groups = visibleNavigation(permissionCodes(me), {
    isPartnerMember: me.partner != null, partnerType: me.partner?.partner_type ?? null,
    isBrandStaff: me.actor_type === "tenant_admin",
  });
  const shortcuts = groups
    .filter((g) => g.label !== "Overview")
    .flatMap((g) => g.items.map((item) => ({ ...item, group: g.label })))
    .filter((item, i, all) => all.findIndex((o) => o.href === item.href) === i)
    .slice(0, 8);

  const stats = [
    { label: "Account type", value: me.actor_type.replaceAll("_", " "), tone: "from-indigo-500 to-violet-500" },
    { label: "Tenant", value: me.tenant_code, tone: "from-sky-500 to-cyan-500" },
    { label: "Permissions", value: String(me.permissions.length), tone: "from-fuchsia-500 to-pink-500" },
    {
      label: "Two-factor",
      value: me.mfa_verified ? "Verified" : "Not verified",
      tone: me.mfa_verified ? "from-emerald-500 to-teal-500" : "from-amber-500 to-orange-500",
    },
  ];

  return (
    <div className="flex flex-col gap-8">
      <section className="relative overflow-hidden rounded-2xl bg-gradient-to-br from-indigo-600 via-violet-600 to-fuchsia-600 p-8 text-white shadow-lg shadow-indigo-200">
        <svg className="pointer-events-none absolute -right-10 -top-10 h-64 w-64 text-white/10" viewBox="0 0 24 24" fill="currentColor" aria-hidden>
          <path d="M21 15.5v-2l-8-5V3.5a1.5 1.5 0 00-3 0V8.5l-8 5v2l8-2.5V18l-2 1.5V21l3.5-1 3.5 1v-1.5L13 18v-5z" />
        </svg>
        <div className="pointer-events-none absolute -bottom-24 left-1/3 h-56 w-56 rounded-full bg-white/10 blur-3xl" />
        <p className="text-sm font-medium text-indigo-100">Welcome back</p>
        <h1 className="mt-1 text-3xl font-semibold !text-white">Hello, {firstName}</h1>
        <p className="mt-2 max-w-xl text-sm text-indigo-100">
          {me.partner
            ? <>You&apos;re working on behalf of <strong className="text-white">{me.partner.legal_name}</strong> ({me.partner.partner_code}).</>
            : ops ? "Here's how the platform is doing today." : "Here's a snapshot of your account and the areas you can work in."}
        </p>
      </section>

      {me.partner && me.partner.status !== "active" && (
        <p className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-amber-100 font-bold text-amber-600">!</span>
          <span>
            {me.partner.legal_name} is <strong>{me.partner.status.replaceAll("_", " ")}</strong>.{" "}
            <Link href="/company" className="font-medium text-amber-800 underline">See your onboarding checklist</Link>
          </span>
        </p>
      )}

      {ops && <OperationsDashboard d={ops} />}

      {!ops && <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {stats.map((s) => (
          <div key={s.label} className="relative overflow-hidden rounded-xl border bg-white p-5">
            <div className={`absolute inset-x-0 top-0 h-1 bg-gradient-to-r ${s.tone}`} />
            <div className="text-xs font-medium uppercase tracking-wider text-slate-500">{s.label}</div>
            <div className="mt-2 text-xl font-semibold capitalize text-slate-900">{s.value}</div>
          </div>
        ))}
      </section>}

      {shortcuts.length > 0 && (
        <section>
          <h2 className="mb-3 text-lg font-semibold">Jump back in</h2>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {shortcuts.map((s) => (
              <Link key={s.href} href={s.href}
                    className="group flex items-center gap-3 rounded-xl border bg-white p-4 transition hover:-translate-y-0.5 hover:border-indigo-200 hover:shadow-md hover:shadow-indigo-100">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-indigo-50 text-indigo-600 transition group-hover:bg-indigo-600 group-hover:text-white">
                  <NavIcon group={s.group} className="h-5 w-5" />
                </span>
                <span className="flex min-w-0 flex-col">
                  <span className="truncate font-medium text-slate-800">{s.label}</span>
                  <span className="truncate text-xs text-slate-500">{s.group}</span>
                </span>
              </Link>
            ))}
          </div>
        </section>
      )}

      {!ops && <section>
        <h2 className="mb-3 text-lg font-semibold">Effective permissions <span className="text-sm font-normal text-slate-400">· hover a badge for its scope</span></h2>
        {me.permissions.length === 0 ? (
          <p className="rounded-xl border border-dashed p-6 text-center text-sm text-slate-500">
            No console permissions are assigned to this account.
          </p>
        ) : (
          <div className="flex flex-wrap gap-1.5 rounded-xl border bg-slate-50/60 p-4">
            {me.permissions.map((p) => (
              <span key={`${p.permission_code}-${p.scope_type}-${p.scope_id}`}
                    title={p.scope_id ? `${p.scope_type}: ${p.scope_id}` : p.scope_type}
                    className="chip bg-white font-mono text-indigo-700 ring-1 ring-indigo-100">
                {p.permission_code}
                {p.scope_type !== "platform" && <span className="font-sans text-slate-400">· {p.scope_type}</span>}
              </span>
            ))}
          </div>
        )}
      </section>}
    </div>
  );
}
