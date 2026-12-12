import type { paths } from "@flyzenia/api-client";
import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { createTicket } from "./actions";
import { CATEGORIES, PriorityChip, SlaChip, TicketStatus } from "./ui";

type ListQuery = NonNullable<paths["/v1/support/tickets"]["get"]["parameters"]["query"]>;
type Query = Record<string, string | string[] | undefined>;
const one = (q: Query, k: string) => (Array.isArray(q[k]) ? q[k]?.[0] : (q[k] as string | undefined)) || undefined;
const PAGE = 50;

export default function SupportPage({ searchParams }: PageProps<"/support">) {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Support</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Support cases from customers, agencies and staff. Replies are emailed to the requester; internal notes stay
          with the support team. First-response targets: urgent 4h · high 8h · normal 24h · low 72h.
        </p>
      </div>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}><Queue searchParams={searchParams} /></Suspense>
    </div>
  );
}

const TABS: { key: string; label: string; count?: keyof Counts }[] = [
  { key: "active", label: "Active" },
  { key: "open", label: "Open", count: "open" },
  { key: "in_progress", label: "In progress", count: "in_progress" },
  { key: "waiting_on_requester", label: "Waiting on requester", count: "waiting_on_requester" },
  { key: "resolved", label: "Resolved", count: "resolved" },
  { key: "closed", label: "Closed", count: "closed" },
  { key: "all", label: "All" },
];
type Counts = { open: number; in_progress: number; waiting_on_requester: number; resolved: number; closed: number };

async function Queue({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const offset = Math.max(0, Number(one(q, "offset") ?? 0) || 0);
  const query: ListQuery = {
    status: (one(q, "status") ?? "active") as ListQuery["status"],
    priority: (one(q, "priority") ?? null) as ListQuery["priority"],
    category: (one(q, "category") ?? null) as ListQuery["category"],
    assigned: (one(q, "assigned") ?? null) as ListQuery["assigned"],
    overdue: one(q, "overdue") === "true", q: one(q, "q") ?? null, limit: PAGE, offset,
  };
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/support/tickets", { params: { query } });
  if (error || !data) return <p className="text-sm text-red-600">You do not have access to support.</p>;
  const staff = data.view === "staff";
  const c = data.counts;
  const link = (patch: Record<string, string | null>) => {
    const base: Record<string, string | null | undefined> = {
      status: query.status, priority: query.priority, category: query.category, assigned: query.assigned,
      overdue: query.overdue ? "true" : null, q: query.q, ...patch,
    };
    const p = new URLSearchParams(Object.entries(base).filter(([, v]) => v) as [string, string][]);
    return `/support?${p}`;
  };

  return (
    <div className="flex flex-col gap-5">
      <div className="grid gap-3 sm:grid-cols-4">
        <Tile label="Open" value={c.open} href={link({ status: "open", offset: null })} />
        <Tile label="Waiting on requester" value={c.waiting_on_requester} href={link({ status: "waiting_on_requester" })} />
        <Tile label="Overdue (no first response)" value={c.overdue} tone={c.overdue ? "red" : undefined}
              href={link({ status: "active", overdue: "true" })} />
        {staff
          ? <Tile label="Unassigned" value={c.unassigned} href={link({ status: "active", assigned: "unassigned" })} />
          : <Tile label="Resolved" value={c.resolved} href={link({ status: "resolved" })} />}
      </div>

      <details className="rounded-xl border bg-white p-5 shadow-xs" open={!!one(q, "booking")}>
        <summary className="cursor-pointer text-base font-semibold">+ New ticket</summary>
        <ActionForm action={createTicket} className="mt-4 grid gap-3 md:grid-cols-4">
          <div className="md:col-span-2"><Field label="Subject *"><input name="subject" required minLength={3} maxLength={200} className={inputClass} /></Field></div>
          <Field label="Category">
            <select name="category" defaultValue="other" className={inputClass}>
              {Object.entries(CATEGORIES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <Field label="Priority">
            <select name="priority" defaultValue="normal" className={inputClass}>
              <option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option><option value="urgent">Urgent</option>
            </select>
          </Field>
          <Field label="Booking reference (optional)">
            <input name="booking_reference" defaultValue={one(q, "booking") ?? ""} placeholder="FZ…" className={`${inputClass} font-mono uppercase`} />
          </Field>
          {staff && (
            <>
              <Field label="On behalf of (name)"><input name="requester_name" placeholder="Leave blank for yourself" className={inputClass} /></Field>
              <Field label="Their email"><input name="requester_email" type="email" className={inputClass} /></Field>
            </>
          )}
          <div className="md:col-span-4"><Field label="Message *"><textarea name="message" required rows={4} className={inputClass} /></Field></div>
          <fieldset className="grid gap-3 rounded-lg border border-dashed p-3 md:col-span-4 md:grid-cols-4">
            <legend className="px-1 text-xs font-medium text-slate-600">Change to a booked trip (needs the booking reference)</legend>
            <Field label="Change">
              <select name="amendment_kind" defaultValue="" className={inputClass}>
                <option value="">No change requested</option>
                <option value="name_correction">Name correction</option>
                <option value="date_change">Date change</option>
              </select>
            </Field>
            <Field label="Name: passenger no."><input name="passenger_sequence" type="number" min={1} max={9} className={inputClass} /></Field>
            <Field label="Corrected given name"><input name="given_name" maxLength={100} className={inputClass} /></Field>
            <Field label="Corrected family name"><input name="family_name" maxLength={100} className={inputClass} /></Field>
            <Field label="Date: journey (1 = outbound)"><input name="journey" type="number" min={1} max={4} className={inputClass} /></Field>
            <Field label="New travel date"><input name="new_date" type="date" className={inputClass} /></Field>
            <Field label="Flexible ± days"><input name="flexible_days" type="number" min={0} max={7} defaultValue={0} className={inputClass} /></Field>
            <p className="self-end text-xs text-slate-500">Support makes the change with the airline and replies with any fare difference.</p>
          </fieldset>
          <div><Submit>Create ticket</Submit></div>
        </ActionForm>
      </details>

      <div className="flex flex-wrap gap-1.5 text-sm">
        {TABS.map((t) => (
          <Link key={t.key} href={link({ status: t.key, overdue: null })}
                className={`rounded-full px-3 py-1 ring-1 ${query.status === t.key && !query.overdue
                  ? "bg-slate-900 text-white ring-slate-900" : "bg-white text-slate-600 ring-slate-200 hover:bg-slate-50"}`}>
            {t.label}{t.count ? ` (${c[t.count]})` : ""}
          </Link>
        ))}
      </div>

      <form className="flex flex-wrap gap-3 text-sm">
        <input type="hidden" name="status" value={query.status ?? "active"} />
        <input name="q" defaultValue={query.q ?? ""} placeholder="Reference, subject, requester or booking" className="w-80 rounded-lg border px-3 py-1.5" />
        <select name="priority" defaultValue={query.priority ?? ""} className="rounded-lg border px-3 py-1.5" aria-label="Priority">
          <option value="">Any priority</option><option value="urgent">Urgent</option><option value="high">High</option>
          <option value="normal">Normal</option><option value="low">Low</option>
        </select>
        <select name="category" defaultValue={query.category ?? ""} className="rounded-lg border px-3 py-1.5" aria-label="Category">
          <option value="">Any category</option>
          {Object.entries(CATEGORIES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        {staff && (
          <select name="assigned" defaultValue={query.assigned ?? ""} className="rounded-lg border px-3 py-1.5" aria-label="Assignee">
            <option value="">Anyone</option><option value="me">Assigned to me</option><option value="unassigned">Unassigned</option>
          </select>
        )}
        <button className="rounded-lg bg-slate-900 px-3 py-1.5 text-white">Filter</button>
      </form>

      {data.items.length === 0 ? <p className="text-sm text-slate-500">No tickets here.</p> : (
        <table className="text-sm">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="pr-4">Ticket</th><th className="pr-4">Status</th><th className="pr-4">Priority</th>
              <th className="pr-4">Requester</th><th className="pr-4">Booking</th>
              {staff && <th className="pr-4">Assignee</th>}<th className="pr-4">Last activity</th><th>Created</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((t) => (
              <tr key={t.id} className="border-t align-top">
                <td className="py-2 pr-4">
                  <Link href={`/support/${t.id}`} className="font-medium text-indigo-600 hover:underline">{t.subject}</Link>
                  <div className="text-xs text-slate-500"><span className="font-mono">{t.reference}</span> · {CATEGORIES[t.category] ?? t.category} · {t.message_count} msg</div>
                </td>
                <td className="py-2 pr-4"><div className="flex flex-col items-start gap-1"><TicketStatus status={t.status} /><SlaChip breached={t.sla_breached} /></div></td>
                <td className="py-2 pr-4"><PriorityChip priority={t.priority} /></td>
                <td className="py-2 pr-4">{t.requester_name}<div className="text-xs text-slate-500">{t.partner_name ?? t.tenant_name}</div></td>
                <td className="py-2 pr-4 font-mono">{t.booking_reference ?? "—"}</td>
                {staff && <td className="py-2 pr-4">{t.assigned_to_name ?? <span className="text-slate-400">unassigned</span>}</td>}
                <td className="py-2 pr-4 text-slate-500">{when(t.last_message_at)}<div className="text-xs">by {t.last_message_by}</div></td>
                <td className="py-2 text-slate-500">{when(t.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="flex gap-3 text-sm">
        {offset > 0 && <Link href={link({ offset: String(Math.max(0, offset - PAGE)) })} className="text-indigo-600 hover:underline">← Previous</Link>}
        {offset + PAGE < data.total && <Link href={link({ offset: String(offset + PAGE) })} className="text-indigo-600 hover:underline">Next →</Link>}
      </div>
    </div>
  );
}

function Tile({ label, value, href, tone }: { label: string; value: number; href: string; tone?: "red" }) {
  return (
    <Link href={href} className={`rounded-xl border bg-white px-4 py-3 shadow-xs transition hover:shadow-sm ${tone === "red" ? "border-red-200" : ""}`}>
      <div className="text-xs font-medium text-slate-500">{label}</div>
      <div className={`text-2xl font-semibold ${tone === "red" ? "text-red-600" : ""}`}>{value}</div>
    </Link>
  );
}
