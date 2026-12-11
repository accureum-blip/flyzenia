import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { RulesTable } from "@/components/funds-ui";
import { RuleFields } from "@/components/rule-fields";
import { permissionCodes, requireMe } from "@/lib/session";
import { addProfileRule, endProfileRule, updateProfile } from "../actions";

export default function ProfilePage({ params }: PageProps<"/pricing/[id]">) {
  return (
    <Suspense fallback={<p className="text-sm text-slate-400">Loading…</p>}>
      <Profile params={params} />
    </Suspense>
  );
}

async function Profile({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const [me, { data: p }] = await Promise.all([
    requireMe(), api.GET("/v1/admin/pricing-profiles/{profile_id}", { params: { path: { profile_id: id } } }),
  ]);
  if (!p) return <p className="text-sm">Profile not found. <Link href="/pricing" className="underline">Back</Link></p>;
  const canManage = permissionCodes(me).includes("pricing.manage");
  return (
    <div className="flex flex-col gap-8">
      <header className="flex flex-col gap-1">
        <Link href="/pricing" className="text-sm font-medium text-indigo-600 hover:underline">← Pricing profiles</Link>
        <h1 className="text-2xl font-semibold">{p.name} <span className="text-sm font-normal text-slate-500">{p.status}</span></h1>
        {p.description && <p className="text-sm text-slate-600">{p.description}</p>}
      </header>

      <section>
        <h2 className="mb-2 font-semibold">Rules</h2>
        <RulesTable rules={p.rules} end={canManage ? (r) => (
          <ActionForm action={endProfileRule}>
            <input type="hidden" name="profile_id" value={p.id} />
            <input type="hidden" name="rule_id" value={r.id} />
            <Submit tone="plain">End</Submit>
          </ActionForm>
        ) : undefined} />
      </section>

      {canManage && p.status === "active" && (
        <section>
          <h2 className="mb-2 font-semibold">Add a rule</h2>
          <ActionForm action={addProfileRule} className="grid max-w-5xl grid-cols-4 gap-3">
            <input type="hidden" name="profile_id" value={p.id} />
            <Field label="Kind">
              <select name="kind" className={inputClass}>
                <option value="markup">Platform markup (% of fare after discount)</option>
                <option value="negotiated_discount">Negotiated discount (% of supplier fare)</option>
                <option value="service_fee">Service fee</option>
                <option value="commission">Commission paid to the partner</option>
              </select>
            </Field>
            <Field label="Currency of fixed amounts"><input name="currency" defaultValue="GBP" maxLength={3} className={inputClass} /></Field>
            <div className="col-span-2" />
            <RuleFields currency="fixed currency" />
            <div className="col-span-4"><Submit>Add rule</Submit></div>
          </ActionForm>
        </section>
      )}

      <section>
        <h2 className="mb-2 font-semibold">Partners on this profile</h2>
        {p.partners.length === 0 ? <p className="text-sm text-slate-500">None yet. Assign a profile on the partner&apos;s page.</p> : (
          <ul className="text-sm">
            {p.partners.map((x) => (
              <li key={x.id}><Link href={`/partners/${x.id}`} className="font-medium text-indigo-600 hover:underline">{x.legal_name}</Link> <span className="font-mono text-slate-500">{x.partner_code}</span></li>
            ))}
          </ul>
        )}
      </section>

      {canManage && (
        <section>
          <h2 className="mb-2 font-semibold">Profile</h2>
          <ActionForm action={updateProfile} className="flex items-end gap-3">
            <input type="hidden" name="profile_id" value={p.id} />
            <Field label="Name"><input name="name" defaultValue={p.name} className={inputClass} /></Field>
            <Field label="Description"><input name="description" defaultValue={p.description ?? ""} className={`${inputClass} w-96`} /></Field>
            <Field label="Status">
              <select name="status" defaultValue={p.status} className={inputClass}>
                <option value="active">active</option><option value="archived">archived</option>
              </select>
            </Field>
            <Submit>Save</Submit>
          </ActionForm>
        </section>
      )}
    </div>
  );
}
