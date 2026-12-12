import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { ClientStatus } from "@/components/api-client-ui";
import { money, when } from "@/lib/format";
import { requestApiAccess, withdrawApiRequest } from "../../api-clients/actions";
import { Loading } from "../../desk/ui";

export default function CompanyApiPage() {
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">API access</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Connect your own website or systems: search and book flights through the API, paid from your account. Manage
          keys, allowed addresses and webhooks here. Ask for a new API client or a plan change below; we email you when it
          has been decided.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Clients /></Suspense>
    </div>
  );
}

const REQUEST_TONE: Record<string, string> = {
  pending: "text-amber-700", approved: "text-green-700", declined: "text-red-700", withdrawn: "text-slate-500",
};

async function Clients() {
  const api = await serverApi();
  const [{ data, error }, { data: plans }, { data: requests }] = await Promise.all([
    api.GET("/v1/partner/api-clients"), api.GET("/v1/partner/api-plans"), api.GET("/v1/partner/api-requests"),
  ]);
  if (!data) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const planOptions = (plans ?? []).map((p) => (
    <option key={p.code} value={p.code}>{p.name}: {money(p.monthly_fee, p.currency)} a month, {p.requests_per_minute}/min</option>
  ));
  return (
    <div className="flex flex-col gap-8 text-sm">
      {data.length === 0 ? <p className="text-slate-500">Your company has no API clients yet.</p> : (
        <ul className="flex flex-col gap-2">
          {data.map((c) => (
            <li key={c.id} className="flex items-center gap-3">
              <Link href={`/company/api/${c.id}`} className="text-indigo-600 hover:underline">{c.name}</Link>
              <ClientStatus status={c.status} />
              <span className="text-slate-600">{c.plan_name ?? "no plan"} · {c.active_keys} active keys · {c.requests_this_month.toLocaleString()} requests this month</span>
            </li>
          ))}
        </ul>
      )}

      {plans && (
        <section className="flex flex-col gap-3">
          <h2 className="font-semibold">Ask for a change</h2>
          <div className="flex flex-wrap gap-6">
            <ActionForm action={requestApiAccess} className="flex max-w-md flex-col gap-2 rounded-lg border p-3">
              <input type="hidden" name="kind" value="new_client" />
              <h3 className="font-medium">A new API client</h3>
              <Field label="Name"><input name="client_name" required minLength={2} maxLength={80} placeholder="Mobile app" className={inputClass} /></Field>
              <Field label="Technical contact"><input name="contact_email" type="email" required className={inputClass} /></Field>
              <Field label="Plan"><select name="plan_code" className={inputClass}>{planOptions}</select></Field>
              <Field label="Note (optional)"><textarea name="note" maxLength={1000} rows={2} className={inputClass} /></Field>
              <div><Submit>Send request</Submit></div>
            </ActionForm>
            {data.length > 0 && (
              <ActionForm action={requestApiAccess} className="flex max-w-md flex-col gap-2 rounded-lg border p-3">
                <input type="hidden" name="kind" value="plan_change" />
                <h3 className="font-medium">A different plan</h3>
                <Field label="Client"><select name="api_client_id" className={inputClass}>
                  {data.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.plan_name ?? "no plan"})</option>)}
                </select></Field>
                <Field label="New plan"><select name="plan_code" className={inputClass}>{planOptions}</select></Field>
                <Field label="Note (optional)"><textarea name="note" maxLength={1000} rows={2} className={inputClass} /></Field>
                <div><Submit>Send request</Submit></div>
              </ActionForm>
            )}
          </div>
        </section>
      )}

      {(requests ?? []).length > 0 && (
        <section className="flex flex-col gap-2">
          <h2 className="font-semibold">Your requests</h2>
          <table>
            <thead><tr className="text-left text-slate-500"><th className="pr-4">Asked</th><th className="pr-4">For</th><th className="pr-4">Plan</th><th className="pr-4">Status</th><th className="pr-4">Note</th><th></th></tr></thead>
            <tbody>
              {(requests ?? []).map((r) => (
                <tr key={r.id} className="border-t align-top">
                  <td className="py-1.5 pr-4">{when(r.created_at)}</td>
                  <td className="pr-4">{r.kind === "new_client" ? `New client “${r.client_name}”` : `Plan change for ${r.current_client_name}`}</td>
                  <td className="pr-4">{r.plan_code}</td>
                  <td className={`pr-4 ${REQUEST_TONE[r.status] ?? ""}`}>{r.status}</td>
                  <td className="pr-4 text-slate-600">{r.decision_note ?? r.note ?? ""}</td>
                  <td>{r.status === "pending" && (
                    <ActionForm action={withdrawApiRequest}><input type="hidden" name="request_id" value={r.id} /><Submit tone="plain">Withdraw</Submit></ActionForm>
                  )}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
