import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { permissionCodes, requireMe } from "@/lib/session";
import { createProfile } from "./actions";

export default function PricingPage() {
  return (
    <Suspense fallback={<p className="text-sm text-slate-400">Loading…</p>}>
      <Profiles />
    </Suspense>
  );
}

async function Profiles() {
  const me = await requireMe();
  if (me.partner) {
    return <p className="text-sm">Your own markup is managed under <Link href="/company/markups" className="font-medium text-indigo-600 hover:underline">Agency markup</Link>.</p>;
  }
  const api = await serverApi();
  const { data: profiles, error } = await api.GET("/v1/admin/pricing-profiles");
  if (!profiles) return <p className="text-sm text-slate-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const canManage = permissionCodes(me).includes("pricing.manage");
  return (
    <div className="flex flex-col gap-8">
      <header>
        <h1 className="text-2xl font-semibold">B2B pricing profiles</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          A profile holds the negotiated discount, platform markup, service fees and commission for the partners on it.
          Profile rules outrank tenant and channel rules; a partner&apos;s own agency markup is added on top.
        </p>
      </header>
      <table className="text-sm">
        <thead>
          <tr className="text-left text-slate-500">
            <th className="pr-4">Profile</th><th className="pr-4">Status</th><th className="pr-4">Rules in force</th>
            <th className="pr-4">Partners</th><th>Created</th>
          </tr>
        </thead>
        <tbody>
          {profiles.map((p) => (
            <tr key={p.id} className="border-t">
              <td className="py-1.5 pr-4"><Link href={`/pricing/${p.id}`} className="font-medium text-indigo-600 hover:underline">{p.name}</Link>
                {p.description && <div className="text-xs text-slate-500">{p.description}</div>}</td>
              <td className="pr-4">{p.status}</td>
              <td className="pr-4">{p.rule_count}</td>
              <td className="pr-4">{p.partner_count}</td>
              <td className="text-slate-500">{when(p.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {canManage && (
        <section>
          <h2 className="mb-2 font-semibold">New profile</h2>
          <ActionForm action={createProfile} className="flex items-end gap-3">
            <Field label="Name"><input name="name" required minLength={2} className={inputClass} /></Field>
            <Field label="Description"><input name="description" className={`${inputClass} w-96`} /></Field>
            <Submit>Create</Submit>
          </ActionForm>
        </section>
      )}
    </div>
  );
}
