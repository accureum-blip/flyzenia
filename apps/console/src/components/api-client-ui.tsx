import { serverApi, type Schemas } from "@flyzenia/web-core/server";
import type { ReactNode } from "react";
import {
  addWebhook, changeApiPlan, createKey, reactivateClient, retryDelivery, revokeKey, suspendClient, updateClient,
  webhookAction,
} from "@/app/(console)/api-clients/actions";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { CsvLink } from "@/components/finance-ui";
import { money, when } from "@/lib/format";
import { crmHref } from "@/lib/paths";

const SCOPES: [string, string][] = [
  ["search", "Search and price flights"], ["bookings.read", "Read bookings"],
  ["bookings.write", "Book and pay"], ["bookings.cancel", "Cancel bookings"],
];
const EVENTS = ["booking.confirmed", "booking.ticketed", "booking.cancelled", "booking.failed", "booking.payment_failed",
  "booking.expired"];

export function ClientStatus({ status }: { status: string }) {
  const tone = status === "active" || status === "delivered" ? "bg-green-100 text-green-800"
    : status === "suspended" || status === "revoked" || status === "failed" || status === "disabled" ? "bg-red-100 text-red-800"
      : "bg-amber-100 text-amber-800";
  return <span className={`rounded-lg px-1.5 py-0.5 text-xs ${tone}`}>{status}</span>;
}

function Section({ title, children, note }: { title: string; children: ReactNode; note?: ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <div>
        <h2 className="font-semibold">{title}</h2>
        {note && <p className="max-w-3xl text-xs text-slate-600">{note}</p>}
      </div>
      {children}
    </section>
  );
}

/** One API client: plan and limits, keys, allowed addresses, webhooks and deliveries, usage and bills.
 *  `staff` adds suspension and plan changes (platform staff only). */
export async function ClientView({ id, staff }: { id: string; staff: boolean }) {
  const api = await serverApi();
  const path = { client_id: id };
  const [{ data: c, error }, { data: hooks }, { data: deliveries }, { data: bills }, plans] = await Promise.all([
    api.GET("/v1/api-clients/{client_id}", { params: { path } }),
    api.GET("/v1/api-clients/{client_id}/webhooks", { params: { path } }),
    api.GET("/v1/api-clients/{client_id}/deliveries", { params: { path } }),
    api.GET("/v1/api-clients/{client_id}/bills", { params: { path } }),
    staff ? api.GET("/v1/admin/api-plans").then((r) => r.data ?? []) : Promise.resolve([] as Schemas["ApiPlanOut"][]),
  ]);
  if (!c) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not found."}</p>;
  const hidden = <input type="hidden" name="client_id" value={c.id} />;
  const sub = c.subscription;
  const today = c.usage[0];
  return (
    <div className="flex flex-col gap-8 text-sm">
      <header className="flex flex-col gap-2">
        <div className="flex flex-wrap items-baseline gap-3">
          <h1 className="text-2xl font-semibold">{c.name}</h1>
          <ClientStatus status={c.status} />
        </div>
        <p className="text-slate-600">
          {c.partner_name}{c.partner_status !== "active" && <span className="text-red-700"> ({c.partner_status})</span>}
          {" "}· {c.contact_email} · registered {when(c.created_at)}
        </p>
        {c.status_reason && <p className="text-red-700">Suspended: {c.status_reason}</p>}
        <p className="text-slate-600">
          API documentation: <a href={`${process.env.PUBLIC_API_URL ?? process.env.API_URL ?? "http://127.0.0.1:8000"}/api/docs`}
            className="text-indigo-600 hover:underline" target="_blank" rel="noreferrer">/api/docs ↗</a>
        </p>
      </header>

      <Section title="Plan & limits">
        {sub ? (
          <p>
            <span className="font-medium">{sub.plan_name}</span> since {sub.starts_on}: {money(sub.monthly_fee, sub.currency)} a month,
            {" "}{sub.included_requests.toLocaleString()} requests included then {money(sub.overage_per_1000, sub.currency)} per 1,000,
            {" "}{money(sub.booking_fee, sub.currency)} per ticketed booking · {sub.requests_per_minute} requests a minute
            {sub.searches_per_day ? `, ${sub.searches_per_day.toLocaleString()} searches a day` : ""}
          </p>
        ) : <p className="text-red-700">No plan: requests are refused.</p>}
        {staff && (
          <div className="flex flex-wrap items-end gap-6">
            <ActionForm action={changeApiPlan} className="flex items-end gap-2">
              {hidden}
              <Field label="Change plan from today">
                <select name="plan_code" defaultValue={sub?.plan_code} className={inputClass}>
                  {plans.filter((p) => p.is_active).map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}
                </select>
              </Field>
              <Submit tone="plain">Change plan</Submit>
            </ActionForm>
            {c.status === "active" ? (
              <ActionForm action={suspendClient} className="flex items-end gap-2">
                {hidden}
                <Field label="Reason"><input name="reason" required minLength={3} className={inputClass} /></Field>
                <Submit tone="danger">Suspend API access</Submit>
              </ActionForm>
            ) : (
              <ActionForm action={reactivateClient}>{hidden}<Submit>Reactivate</Submit></ActionForm>
            )}
          </div>
        )}
      </Section>

      <Section title="Keys" note="Send a key in the X-API-Key header. The full key is shown once when it is created; only its prefix is kept. Revoking works at once. Sandbox keys (fz_test_…) search a test supplier and simulate bookings: paying tickets at once with no money taken (card token tok_decline simulates a decline), webhooks carry livemode false, and nothing is metered or billed.">
        {c.keys.length === 0 ? <p className="text-slate-500">No keys yet.</p> : (
          <table>
            <thead><tr className="text-left text-slate-500"><th className="pr-4">Name</th><th className="pr-4">Mode</th><th className="pr-4">Prefix</th><th className="pr-4">Scopes</th><th className="pr-4">Expires</th><th className="pr-4">Last used</th><th className="pr-4">Status</th><th></th></tr></thead>
            <tbody>
              {c.keys.map((k) => (
                <tr key={k.id} className="border-t">
                  <td className="py-1.5 pr-4">{k.name}</td>
                  <td className="pr-4">{k.environment === "test" ? <span className="rounded-lg bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800">sandbox</span> : "live"}</td>
                  <td className="pr-4 font-mono">{k.prefix}…</td>
                  <td className="pr-4">{k.scopes.join(", ")}</td>
                  <td className="pr-4">{k.expires_at ? when(k.expires_at) : "never"}</td>
                  <td className="pr-4">{k.last_used_at ? `${when(k.last_used_at)} from ${k.last_used_ip ?? "?"}` : "never"}</td>
                  <td className="pr-4"><ClientStatus status={k.status} /></td>
                  <td>{k.status === "active" && (
                    <ActionForm action={revokeKey}>{hidden}<input type="hidden" name="key_id" value={k.id} /><Submit tone="danger">Revoke</Submit></ActionForm>
                  )}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {c.status === "active" && (
          <ActionForm action={createKey} className="flex max-w-3xl flex-col gap-2 rounded-lg border p-3">
            {hidden}
            <div className="flex flex-wrap items-end gap-3">
              <Field label="Key name"><input name="name" required minLength={2} maxLength={60} placeholder="Production server" className={inputClass} /></Field>
              <Field label="Last valid day (optional)"><input name="expires_on" type="date" className={inputClass} /></Field>
              <Field label="Mode">
                <select name="environment" defaultValue="live" className={inputClass}>
                  <option value="live">Live: real bookings, charged and billed</option>
                  <option value="test">Sandbox: test supplier, simulated bookings, nothing charged</option>
                </select>
              </Field>
            </div>
            <fieldset className="flex flex-wrap gap-4">
              {SCOPES.map(([s, label]) => (
                <label key={s} className="flex items-center gap-1"><input type="checkbox" name="scopes" value={s} defaultChecked />{label}</label>
              ))}
            </fieldset>
            <div><Submit>Create key</Submit></div>
          </ActionForm>
        )}
      </Section>

      <Section title="Allowed addresses" note="Only requests from these IP addresses or networks are accepted. Leave empty to allow any address.">
        <ActionForm action={updateClient} className="flex flex-wrap items-end gap-3">
          {hidden}
          <Field label="Addresses (comma or space separated)">
            <input name="allowed_ips" defaultValue={c.allowed_ips.join(", ")} placeholder="203.0.113.0/24" className={`${inputClass} w-96 font-mono`} />
          </Field>
          <Field label="Technical contact"><input name="contact_email" type="email" required defaultValue={c.contact_email} className={inputClass} /></Field>
          <Submit tone="plain">Save</Submit>
        </ActionForm>
      </Section>

      <Section title="Webhooks" note={<>Booking events are POSTed as JSON, signed with <code>Flyzenia-Signature: t=…,v1=HMAC-SHA256(secret, &quot;t.body&quot;)</code>. Failed deliveries are retried for about two days. Each event has a <code>sequence</code> number, and a booking&apos;s events are delivered in order. An endpoint is disabled after five deliveries in a row fail for good.</>}>
        {(hooks ?? []).map((h) => (
          <div key={h.id} className="flex flex-col gap-1 rounded-lg border p-3">
            <div className="flex flex-wrap items-center gap-3">
              <span className="font-mono">{h.url}</span><ClientStatus status={h.status} />
              {h.pending > 0 && <span className="text-amber-700">{h.pending} pending</span>}
              {h.failed > 0 && <span className="text-red-700">{h.failed} failed</span>}
              {h.status === "active" && h.consecutive_failures > 0 && <span className="text-amber-700">{h.consecutive_failures} failed in a row</span>}
            </div>
            {h.disabled_reason && <p className="text-xs text-red-700">{h.disabled_reason}{h.disabled_at && ` (${when(h.disabled_at)})`}. Fix the endpoint, then enable it again.</p>}
            <p className="text-xs text-slate-600">{h.events.join(", ")}{h.description && ` · ${h.description}`}</p>
            <div className="flex flex-wrap gap-2">
              {(h.status === "active" ? ["test", "rotate", "disable", "delete"] : ["enable", "delete"]).map((op) => (
                <ActionForm key={op} action={webhookAction}>
                  {hidden}<input type="hidden" name="endpoint_id" value={h.id} /><input type="hidden" name="op" value={op} />
                  <Submit tone={op === "delete" ? "danger" : "plain"}>
                    {{ test: "Send test", rotate: "Rotate secret", disable: "Disable", enable: "Enable", delete: "Delete" }[op]}
                  </Submit>
                </ActionForm>
              ))}
            </div>
          </div>
        ))}
        {c.status === "active" && (
          <ActionForm action={addWebhook} className="flex max-w-3xl flex-col gap-2 rounded-lg border p-3">
            {hidden}
            <div className="flex flex-wrap items-end gap-3">
              <Field label="Endpoint URL"><input name="url" type="url" required placeholder="https://example.com/flyzenia" className={`${inputClass} w-96`} /></Field>
              <Field label="Description"><input name="description" maxLength={200} className={inputClass} /></Field>
            </div>
            <fieldset className="flex flex-wrap gap-4">
              {EVENTS.map((e) => (
                <label key={e} className="flex items-center gap-1"><input type="checkbox" name="events" value={e} defaultChecked={e !== "booking.expired"} />{e}</label>
              ))}
            </fieldset>
            <div><Submit>Add endpoint</Submit></div>
          </ActionForm>
        )}
        {(deliveries ?? []).length > 0 && (
          <table>
            <thead><tr className="text-left text-slate-500"><th className="pr-4">When</th><th className="pr-4">Event</th><th className="pr-4">Booking</th><th className="pr-4">Endpoint</th><th className="pr-4">Status</th><th className="pr-4">Attempts</th><th className="pr-4">Last result</th><th></th></tr></thead>
            <tbody>
              {(deliveries ?? []).slice(0, 25).map((d) => (
                <tr key={d.id} className="border-t">
                  <td className="py-1.5 pr-4">{when(d.created_at)}</td>
                  <td className="pr-4 font-mono">{d.event_type}</td>
                  <td className="pr-4 font-mono">{d.booking_reference ?? "—"}</td>
                  <td className="max-w-56 truncate pr-4 font-mono" title={d.url}>{d.url}</td>
                  <td className="pr-4"><ClientStatus status={d.status} /></td>
                  <td className="pr-4">{d.attempts}{d.status === "pending" && d.attempts > 0 && <span className="text-slate-500"> · next {when(d.next_attempt_at)}</span>}</td>
                  <td className="pr-4">{d.last_error ?? (d.last_status_code ? `HTTP ${d.last_status_code}` : "—")}</td>
                  <td>{d.status !== "pending" && (
                    <ActionForm action={retryDelivery}>{hidden}<input type="hidden" name="delivery_id" value={d.id} /><Submit tone="plain">Redeliver</Submit></ActionForm>
                  )}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>

      <Section title="Usage" note="Requests per UTC day (last 31 days). Rejected means rate limited or over the daily search limit.">
        {today && <p>This month: {c.requests_this_month.toLocaleString()} requests.</p>}
        {c.usage.length === 0 ? <p className="text-slate-500">No requests yet.</p> : (
          <table>
            <thead><tr className="text-left text-slate-500"><th className="pr-4">Day</th><th className="pr-4 text-right">Requests</th><th className="pr-4 text-right">Searches</th><th className="pr-4 text-right">Bookings</th><th className="pr-4 text-right">Rejected</th></tr></thead>
            <tbody>
              {c.usage.map((u) => (
                <tr key={u.day} className="border-t">
                  <td className="py-1 pr-4">{u.day}</td><td className="pr-4 text-right">{u.requests.toLocaleString()}</td>
                  <td className="pr-4 text-right">{u.searches.toLocaleString()}</td><td className="pr-4 text-right">{u.bookings}</td>
                  <td className={`pr-4 text-right ${u.rejected ? "text-red-700" : ""}`}>{u.rejected}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>

      <Section title="Bills">
        <div><CsvLink path={`/v1/api-clients/${c.id}/bills`} query={{}} /></div>
        <ApiBillTable rows={bills ?? []} />
      </Section>
    </div>
  );
}

/** API usage bills. `action` renders per-row controls (finance: record payment). */
export function ApiBillTable({ rows, showClient = false, action }: {
  rows: Schemas["ApiBillOut"][]; showClient?: boolean; action?: (b: Schemas["ApiBillOut"]) => ReactNode;
}) {
  if (rows.length === 0) return <p className="text-sm text-slate-500">No bills yet.</p>;
  const tone = (s: string) => s === "paid" ? "text-green-700" : s === "overdue" ? "text-red-700" : "";
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-4">Bill</th>{showClient && <th className="pr-4">Client</th>}<th className="pr-4">Month</th><th className="pr-4">Due</th>
          <th className="pr-4 text-right">Subscription</th><th className="pr-4 text-right">Requests</th><th className="pr-4 text-right">Request fees</th>
          <th className="pr-4 text-right">Bookings</th><th className="pr-4 text-right">Booking fees</th><th className="pr-4 text-right">Total</th><th className="pr-4">Status</th><th className="pr-4"></th>{action && <th></th>}
        </tr>
      </thead>
      <tbody>
        {rows.map((b) => (
          <tr key={b.id} className="border-t align-top">
            <td className="py-1.5 pr-4 font-mono">{b.bill_number}</td>
            {showClient && <td className="pr-4">{b.client_name}<span className="text-slate-500"> · {b.partner_name}</span></td>}
            <td className="pr-4">{b.period_from.slice(0, 7)}</td>
            <td className="pr-4">{b.due_date}</td>
            <td className="pr-4 text-right">{money(b.subscription_fee, b.currency)}</td>
            <td className="pr-4 text-right" title={`${b.billable_requests.toLocaleString()} above the allowance`}>{b.requests.toLocaleString()}</td>
            <td className="pr-4 text-right">{money(b.request_fees, b.currency)}</td>
            <td className="pr-4 text-right">{b.bookings}</td>
            <td className="pr-4 text-right">{money(b.booking_fees, b.currency)}</td>
            <td className="pr-4 text-right font-medium">{money(b.total, b.currency)}</td>
            <td className={`pr-4 ${tone(b.status)}`}>{b.status}{b.paid_reference && <span className="text-slate-500"> · {b.paid_reference}</span>}</td>
            <td className="pr-4"><a className="text-blue-700 underline" href={crmHref(`/export/v1/api-clients/${b.api_client_id}/bills/${b.id}/pdf`)}>PDF</a></td>
            {action && <td>{action(b)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
