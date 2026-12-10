import Link from "next/link";
import { Suspense } from "react";
import { requireMe } from "@/lib/session";

export default function DashboardPage() {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Dashboard</h1>
      <Suspense fallback={<p className="text-gray-400">Loading…</p>}>
        <Overview />
      </Suspense>
    </div>
  );
}

async function Overview() {
  const me = await requireMe();
  return (
    <>
      {me.partner && me.partner.status !== "active" && (
        <p className="rounded border border-amber-300 bg-amber-50 p-3 text-sm">
          {me.partner.legal_name} is <strong>{me.partner.status.replaceAll("_", " ")}</strong>.{" "}
          <Link href="/company" className="text-sky-700 underline">See your onboarding checklist</Link>
        </p>
      )}
      <dl className="grid max-w-xl grid-cols-[10rem_1fr] gap-y-2 text-sm">
        <dt className="text-gray-500">Signed in as</dt><dd>{me.full_name ?? me.email}</dd>
        <dt className="text-gray-500">Account type</dt><dd>{me.actor_type}</dd>
        <dt className="text-gray-500">Tenant</dt><dd>{me.tenant_code}</dd>
        {me.partner && <><dt className="text-gray-500">Partner</dt><dd>{me.partner.legal_name} ({me.partner.partner_code})</dd></>}
        <dt className="text-gray-500">MFA</dt><dd>{me.mfa_verified ? "verified" : "not verified"}</dd>
      </dl>
      <section>
        <h2 className="mb-2 font-semibold">Effective permissions</h2>
        {me.permissions.length === 0 ? (
          <p className="text-sm text-gray-500">No console permissions are assigned to this account.</p>
        ) : (
          <table className="text-sm">
            <thead>
              <tr className="text-left text-gray-500"><th className="pr-6">Permission</th><th className="pr-6">Scope</th><th>Scope id</th></tr>
            </thead>
            <tbody>
              {me.permissions.map((p) => (
                <tr key={`${p.permission_code}-${p.scope_type}-${p.scope_id}`}>
                  <td className="pr-6 font-mono">{p.permission_code}</td>
                  <td className="pr-6">{p.scope_type}</td>
                  <td className="font-mono text-xs text-gray-500">{p.scope_id ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}
