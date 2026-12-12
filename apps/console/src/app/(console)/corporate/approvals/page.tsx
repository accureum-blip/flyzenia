import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { requireMe } from "@/lib/session";
import { Loading, one, type Query } from "../../desk/ui";
import { addDelegation, endDelegation } from "../actions";
import { ApprovalTable, NotCorporate } from "../ui";

const FILTERS = [["pending", "Waiting"], ["approved", "Approved"], ["rejected", "Rejected"], ["expired", "Expired"], ["cancelled", "Withdrawn"], ["", "All"]];

export default function ApprovalsPage({ searchParams }: PageProps<"/corporate/approvals">) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Approvals</h1>
      <Suspense fallback={<Loading />}><Inbox searchParams={searchParams} /></Suspense>
      <Suspense><Cover /></Suspense>
    </div>
  );
}

type Status = "pending" | "approved" | "rejected" | "expired" | "cancelled";

async function Inbox({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const status = (one(q, "status") ?? (q.status === "" ? "" : "pending")) as Status | "";
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/corporate/approvals", { params: { query: status ? { status } : {} } });
  if (!data) return <NotCorporate error={error} />;
  return (
    <div className="flex flex-col gap-4 text-sm">
      <nav className="flex gap-3">
        {FILTERS.map(([value, label]) => (
          <Link key={value} href={`/corporate/approvals?status=${value}`}
                className={status === value ? "font-semibold underline" : "text-sky-700"}>{label}</Link>
        ))}
      </nav>
      <p className="text-slate-500">
        Open a trip to approve or reject it. An approved trip is charged to the company account and booked straight away;
        if the airline&apos;s price has run out by then, approving finds the same flights again as long as the price has not gone up.
        Requests not decided in time expire, and approvers get one reminder while a request waits.
      </p>
      <ApprovalTable rows={data} />
    </div>
  );
}

/** Holiday cover: an approver's requests also reach a colleague for a period. Managers can set it up for anyone. */
async function Cover() {
  const api = await serverApi();
  const [user, { data: me }, { data: list }, { data: setup }] = await Promise.all([
    requireMe(), api.GET("/v1/corporate/me"), api.GET("/v1/corporate/delegations"), api.GET("/v1/corporate/setup"),
  ]);
  if (!me || !list || !(me.can_approve || me.can_manage)) return null;
  // Approvers hand over their own requests, so they are not offered as their own cover; managers may cover others.
  const people = (setup?.users ?? []).filter((u) => me.can_manage || u.user_id !== user.id);
  const approvers = people.filter((u) => u.can_approve);
  const today = new Date().toISOString().slice(0, 10);
  return (
    <section className="flex flex-col gap-3 text-sm">
      <h2 className="text-lg font-semibold">Cover while away</h2>
      <p className="text-slate-500">While cover is active, requests for the approver are also sent to the colleague, who can decide them.</p>
      {list.length > 0 && (
        <table className="max-w-4xl">
          <thead className="text-left text-xs text-slate-500"><tr><th className="py-1 pr-4">Approver</th><th className="pr-4">Covered by</th><th className="pr-4">From</th><th className="pr-4">Until</th><th className="pr-4">Note</th><th /></tr></thead>
          <tbody>
            {list.map((d) => (
              <tr key={d.id} className="border-t">
                <td className="py-1.5 pr-4">{d.delegator_name}</td>
                <td className="pr-4">{d.delegate_name}</td>
                <td className="pr-4">{when(d.starts_at)}</td>
                <td className="pr-4">{when(d.ends_at)}</td>
                <td className="pr-4">{d.note ?? "—"}{d.revoked_at ? " · ended" : d.active ? " · active" : new Date(d.ends_at) < new Date() ? " · finished" : " · upcoming"}</td>
                <td>
                  {!d.revoked_at && new Date(d.ends_at) > new Date() && (
                    <ActionForm action={endDelegation}><input type="hidden" name="delegation_id" value={d.id} /><Submit tone="plain">End</Submit></ActionForm>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ActionForm action={addDelegation} className="grid max-w-4xl gap-3 rounded-lg border p-3 md:grid-cols-3">
        {me.can_manage && (
          <Field label="Approver">
            <select name="delegator_user_id" defaultValue="" className={inputClass}>
              <option value="">Me</option>
              {approvers.map((u) => <option key={u.user_id} value={u.user_id}>{u.name}</option>)}
            </select>
          </Field>
        )}
        <Field label="Covered by *">
          <select name="delegate_user_id" required defaultValue="" className={inputClass}>
            <option value="" disabled>Choose a colleague</option>
            {people.map((u) => <option key={u.user_id} value={u.user_id}>{u.name} ({u.email})</option>)}
          </select>
        </Field>
        <Field label="From"><input name="starts_on" type="date" min={today} className={inputClass} /></Field>
        <Field label="Until (inclusive) *"><input name="ends_on" type="date" required min={today} className={inputClass} /></Field>
        <Field label="Note"><input name="note" maxLength={200} placeholder="e.g. Annual leave" className={inputClass} /></Field>
        <div className="self-end"><Submit>Set up cover</Submit></div>
      </ActionForm>
    </section>
  );
}
