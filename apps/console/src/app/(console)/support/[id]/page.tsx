import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { money, StatusBadge, when } from "@/lib/format";
import { replyTicket, updateTicket } from "../actions";
import { CATEGORIES, PriorityChip, SlaChip, STATUS_LABEL, TicketStatus } from "../ui";

export default function TicketPage({ params }: PageProps<"/support/[id]">) {
  return (
    <div className="flex flex-col gap-6 text-sm">
      <Link href="/support" className="font-medium text-indigo-600 hover:underline">← Support</Link>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}><Ticket params={params} /></Suspense>
    </div>
  );
}

async function Ticket({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const { data: t } = await api.GET("/v1/support/tickets/{ticket_id}", { params: { path: { ticket_id: id } } });
  if (!t) return <p className="text-red-600">Ticket not found, or you do not have access.</p>;
  const assignees = t.can_manage ? (await api.GET("/v1/support/assignees")).data ?? [] : [];
  const closed = t.status === "closed";

  return (
    <>
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-2xl font-semibold">{t.subject}</h1>
          <TicketStatus status={t.status} /><PriorityChip priority={t.priority} /><SlaChip breached={t.sla_breached} />
        </div>
        <div className="text-slate-500">
          <span className="font-mono">{t.reference}</span> · {CATEGORIES[t.category] ?? t.category} · raised by{" "}
          <strong className="font-medium text-slate-700">{t.requester_name}</strong>
          {t.requester_email && <> ({t.requester_email})</>} · {t.partner_name ?? t.tenant_name} · {when(t.created_at)}
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
        <div className="flex flex-col gap-4">
          <ol className="flex flex-col gap-3">
            {t.messages.map((m) => m.author_kind === "system" ? (
              <li key={m.id} className="text-center text-xs text-slate-400">— {m.body} · {m.author_name} · {when(m.created_at)} —</li>
            ) : (
              <li key={m.id} className={`rounded-xl border p-4 shadow-xs ${m.is_internal
                ? "border-amber-200 bg-amber-50" : m.author_kind === "staff" ? "border-indigo-100 bg-indigo-50/40" : "bg-white"}`}>
                <div className="mb-1.5 flex flex-wrap items-center gap-2 text-xs">
                  <strong className="text-slate-800">{m.author_name ?? t.requester_name}</strong>
                  <span className="text-slate-500">{m.author_kind === "staff" ? "Support" : "Requester"}</span>
                  {m.is_internal && <span className="rounded-full bg-amber-200 px-2 py-0.5 font-medium text-amber-900">Internal note</span>}
                  <span className="ml-auto text-slate-400">{when(m.created_at)}</span>
                </div>
                <p className="whitespace-pre-wrap text-slate-700">{m.body}</p>
              </li>
            ))}
          </ol>

          {t.can_reply && !closed && (
            <section className="rounded-xl border bg-white p-4 shadow-xs">
              <ActionForm key={t.updated_at} action={replyTicket} className="flex flex-col gap-3">
                <input type="hidden" name="ticket_id" value={t.id} />
                <Field label={t.can_manage ? "Reply to requester, or add an internal note" : "Your reply"}>
                  <textarea name="body" required rows={5} className={inputClass} />
                </Field>
                <div className="flex flex-wrap items-center gap-4">
                  {t.can_manage && (
                    <>
                      <label className="flex items-center gap-2"><input type="checkbox" name="internal" /> Internal note (not sent)</label>
                      <label className="flex items-center gap-2 text-xs text-slate-600">
                        Then set status
                        <select name="status" defaultValue="" className="rounded-lg border px-2 py-1 text-xs">
                          <option value="">Waiting on requester (default)</option>
                          <option value="in_progress">In progress</option>
                          <option value="resolved">Resolved</option>
                          <option value="closed">Closed</option>
                        </select>
                      </label>
                    </>
                  )}
                  <Submit>{t.can_manage ? "Send" : "Send reply"}</Submit>
                </div>
              </ActionForm>
            </section>
          )}
          {closed && <p className="text-slate-500">This ticket is closed.{t.can_manage ? " Reopen it from the panel to reply." : " Raise a new ticket if you need more help."}</p>}
        </div>

        <aside className="flex flex-col gap-4">
          <section className="rounded-xl border bg-white p-4 shadow-xs">
            <h2 className="mb-2 font-semibold">Details</h2>
            <dl className="grid grid-cols-[7rem_1fr] gap-y-1 text-xs">
              <dt className="text-slate-500">Assignee</dt><dd>{t.assigned_to_name ?? "—"}</dd>
              <dt className="text-slate-500">First reply due</dt><dd className={t.sla_breached ? "font-medium text-red-600" : ""}>{when(t.sla_due_at)}</dd>
              <dt className="text-slate-500">First reply</dt><dd>{t.first_response_at ? when(t.first_response_at) : "—"}</dd>
              <dt className="text-slate-500">Resolved</dt><dd>{t.resolved_at ? when(t.resolved_at) : "—"}</dd>
              <dt className="text-slate-500">Updated</dt><dd>{when(t.updated_at)}</dd>
            </dl>
          </section>

          {t.booking && (
            <section className="rounded-xl border bg-white p-4 shadow-xs">
              <h2 className="mb-2 font-semibold">Booking</h2>
              <div className="flex items-center gap-2">
                <Link href={`/bookings/${t.booking.id}`} className="font-mono font-medium text-indigo-600 hover:underline">{t.booking.reference}</Link>
                <StatusBadge status={t.booking.status} />
              </div>
              <div className="mt-1 text-xs text-slate-600">
                {t.booking.route ?? "—"}{t.booking.departure_at && <> · departs {when(t.booking.departure_at)}</>}
              </div>
              <div className="mt-1 text-xs text-slate-600">{money(t.booking.total_amount, t.booking.currency)}</div>
              {t.amendment && <Amendment a={t.amendment} />}
            </section>
          )}

          {t.can_manage ? (
            <section className="rounded-xl border bg-white p-4 shadow-xs">
              <h2 className="mb-2 font-semibold">Manage</h2>
              {/* keyed on the last update so the fields always show the ticket's current values */}
              <ActionForm key={t.updated_at} action={updateTicket} className="flex flex-col gap-3">
                <input type="hidden" name="ticket_id" value={t.id} />
                <Field label="Status">
                  <select name="status" defaultValue={t.status} className={inputClass}>
                    {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </Field>
                <Field label="Priority">
                  <select name="priority" defaultValue={t.priority} className={inputClass}>
                    <option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option><option value="urgent">Urgent</option>
                  </select>
                </Field>
                <Field label="Category">
                  <select name="category" defaultValue={t.category} className={inputClass}>
                    {Object.entries(CATEGORIES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </Field>
                <Field label="Assignee">
                  <select name="assigned_to_user_id" defaultValue={t.assigned_to_user_id ?? ""} className={inputClass}>
                    <option value="">Unassigned</option>
                    {assignees.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
                  </select>
                </Field>
                <div><Submit>Update</Submit></div>
              </ActionForm>
            </section>
          ) : !closed && (
            <section className="rounded-xl border bg-white p-4 shadow-xs">
              <h2 className="mb-2 font-semibold">Done?</h2>
              <ActionForm action={updateTicket} className="flex flex-col gap-2">
                <input type="hidden" name="ticket_id" value={t.id} />
                <input type="hidden" name="status" value="closed" />
                <p className="text-xs text-slate-500">Close the ticket if your issue is sorted.</p>
                <div><Submit tone="plain">Close ticket</Submit></div>
              </ActionForm>
            </section>
          )}
        </aside>
      </div>
    </>
  );
}

function Amendment({ a }: { a: Record<string, unknown> }) {
  const s = (k: string) => (a[k] == null ? "—" : String(a[k]));
  return (
    <div className="mt-3 rounded-lg bg-amber-50 p-3 text-xs text-amber-900">
      {a.kind === "name_correction" ? (
        <>
          <div className="font-semibold">Name correction · passenger {s("passenger_sequence")}</div>
          <div>{s("previous_name")} → {s("given_name")} {s("family_name")}</div>
        </>
      ) : (
        <>
          <div className="font-semibold">Date change · journey {s("journey")}</div>
          <div>Travel on {s("new_date")}{Number(a.flexible_days) > 0 && ` (± ${s("flexible_days")} days)`}</div>
        </>
      )}
    </div>
  );
}
