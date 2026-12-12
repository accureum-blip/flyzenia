import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { ClientStatus } from "@/components/api-client-ui";
import { Loading } from "../desk/ui";
import { when } from "@/lib/format";
import { createClient, decideApiRequest } from "./actions";

export default function ApiClientsPage() {
  return (
    <div className="flex flex-col gap-8">
      <header>
        <h1 className="text-2xl font-semibold">API clients</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Agencies and wholesalers can search and book through the distribution API. Bookings are made for the partner,
          on the API channel, and paid from the partner&apos;s wallet, credit or a card. Each client has a plan (limits and
          prices) and its own keys and webhooks, which the partner&apos;s administrators manage.{" "}
          <Link href="/api-clients/plans" className="text-indigo-600 hover:underline">Plans</Link>
        </p>
      </header>
      <Suspense fallback={<Loading />}><Requests /></Suspense>
      <Suspense fallback={<Loading />}><Clients /></Suspense>
    </div>
  );
}

async function Requests() {
  const api = await serverApi();
  const { data } = await api.GET("/v1/admin/api-requests", { params: { query: { status: "pending" } } });
  if (!data || data.length === 0) return null;
  return (
    <section className="flex flex-col gap-2 text-sm">
      <h2 className="font-semibold">Requests from partners ({data.length})</h2>
      <table>
        <thead><tr className="text-left text-slate-500"><th className="pr-4">Asked</th><th className="pr-4">Partner</th><th className="pr-4">Request</th><th className="pr-4">Note</th><th></th></tr></thead>
        <tbody>
          {data.map((r) => (
            <tr key={r.id} className="border-t align-top">
              <td className="py-1.5 pr-4">{when(r.created_at)}<div className="text-xs text-slate-500">{r.requested_by_email}</div></td>
              <td className="pr-4">{r.partner_name}</td>
              <td className="pr-4">
                {r.kind === "new_client"
                  ? <>New client <span className="font-medium">{r.client_name}</span> on {r.plan_code}<div className="text-xs text-slate-500">{r.contact_email}</div></>
                  : <>Move <span className="font-medium">{r.current_client_name}</span> from {r.current_plan_code ?? "no plan"} to {r.plan_code}</>}
              </td>
              <td className="max-w-64 pr-4 text-slate-600">{r.note}</td>
              <td>
                <div className="flex flex-wrap items-end gap-2">
                  <ActionForm action={decideApiRequest}>
                    <input type="hidden" name="request_id" value={r.id} /><input type="hidden" name="approve" value="1" />
                    <Submit>Approve</Submit>
                  </ActionForm>
                  <ActionForm action={decideApiRequest} className="flex items-end gap-2">
                    <input type="hidden" name="request_id" value={r.id} /><input type="hidden" name="approve" value="0" />
                    <Field label="Reason"><input name="note" required maxLength={500} className={inputClass} /></Field>
                    <Submit tone="danger">Decline</Submit>
                  </ActionForm>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

async function Clients() {
  const api = await serverApi();
  const [{ data: clients, error }, { data: plans }, { data: partners }] = await Promise.all([
    api.GET("/v1/admin/api-clients"), api.GET("/v1/admin/api-plans"),
    api.GET("/v1/admin/partners", { params: { query: { status: "active", limit: 200 } } }),
  ]);
  if (!clients) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const eligible = (partners ?? []).filter((p) => p.partner_type === "agency" || p.partner_type === "wholesaler");
  return (
    <>
      {clients.length === 0 ? <p className="text-sm text-slate-500">No API clients yet.</p> : (
        <table className="text-sm">
          <thead>
            <tr className="text-left text-slate-500"><th className="pr-4">Client</th><th className="pr-4">Partner</th><th className="pr-4">Status</th><th className="pr-4">Plan</th><th className="pr-4 text-right">Active keys</th><th className="pr-4 text-right">Requests this month</th></tr>
          </thead>
          <tbody>
            {clients.map((c) => (
              <tr key={c.id} className="border-t">
                <td className="py-1.5 pr-4"><Link href={`/api-clients/${c.id}`} className="text-indigo-600 hover:underline">{c.name}</Link></td>
                <td className="pr-4">{c.partner_name}</td>
                <td className="pr-4"><ClientStatus status={c.status} /></td>
                <td className="pr-4">{c.plan_name ?? "—"}</td>
                <td className="pr-4 text-right">{c.active_keys}</td>
                <td className="pr-4 text-right">{c.requests_this_month.toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <section>
        <h2 className="mb-2 font-semibold">Register a client</h2>
        <ActionForm action={createClient} className="grid max-w-3xl grid-cols-2 gap-3">
          <input type="hidden" name="action_key" value={newActionKey()} />
          <Field label="Partner">
            <select name="partner_id" required className={inputClass}>
              {eligible.map((p) => <option key={p.id} value={p.id}>{p.trading_name ?? p.legal_name} ({p.partner_code})</option>)}
            </select>
          </Field>
          <Field label="Client name"><input name="name" required minLength={2} maxLength={80} placeholder="Online shop" className={inputClass} /></Field>
          <Field label="Technical contact email"><input name="contact_email" type="email" required className={inputClass} /></Field>
          <Field label="Plan">
            <select name="plan_code" className={inputClass}>
              {(plans ?? []).filter((p) => p.is_active).map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}
            </select>
          </Field>
          <Field label="Allowed addresses (optional)"><input name="allowed_ips" placeholder="203.0.113.0/24" className={`${inputClass} font-mono`} /></Field>
          <div className="col-span-2"><Submit>Register client</Submit></div>
        </ActionForm>
      </section>
    </>
  );
}
