import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, inputClass, Submit } from "@/components/action-form";
import { JourneyRow } from "@/components/journey";
import { money, StatusBadge, when } from "@/lib/format";
import { cancelBooking, pay } from "../../../desk/actions";
import { Loading, Row } from "../../../desk/ui";
import { decideApproval, withdrawApproval } from "../../actions";
import { ApprovalBadge, Violations } from "../../ui";

const METHOD_LABEL: Record<string, string> = { wallet: "Company wallet", credit: "Company credit account", card: "Card" };

export default function TripPage({ params }: PageProps<"/corporate/trips/[id]">) {
  return <Suspense fallback={<Loading />}><Trip params={params} /></Suspense>;
}

async function Trip({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const { data: b } = await api.GET("/v1/bookings/{booking_id}", { params: { path: { booking_id: id } } });
  if (!b) return <p className="text-sm">Trip not found or not visible to you. <Link href="/corporate" className="underline">Back</Link></p>;
  const c = b.corporate;
  const options = (b.payment_options ?? []).filter((o) => o.method !== "card");
  return (
    <div className="flex flex-col gap-6 text-sm">
      <div className="flex items-center gap-4">
        <h1 className="font-mono text-2xl font-semibold">{b.reference}</h1>
        <StatusBadge status={b.status} />
        {c && <ApprovalBadge status={c.approval_status} />}
        <span className="text-lg font-semibold">{money(b.total_amount, b.currency)}</span>
      </div>

      {c && (
        <section className="max-w-3xl rounded-lg border p-4">
          <h2 className="mb-2 font-semibold">Business trip</h2>
          <dl className="grid grid-cols-[10rem_1fr] gap-y-1">
            <Row label="Traveller">{c.employee_name}{c.department_name ? ` · ${c.department_name}` : ""}</Row>
            <Row label="Booked by">{b.booked_by_name ?? "—"}</Row>
            <Row label="Travel policy">
              <Violations items={c.violations.map((v) => ({ code: v.code ?? "", message: v.message ?? v.code ?? "" }))} />
            </Row>
            {c.traveller_reason && <Row label="Business reason">{c.traveller_reason}</Row>}
            <Row label="Approval">
              <ApprovalBadge status={c.approval_status} />
              {c.approval_status === "pending" && ` · waiting for ${c.approver_name ?? "any company approver"} · respond by ${when(b.offer_expires_at)} UTC`}
            </Row>
            {c.decided_by_name && <Row label="Decided">{c.decided_by_name} · {when(c.decided_at)}{c.decision_note ? ` · “${c.decision_note}”` : ""}</Row>}
            <Row label="Charged to">
              {c.allocations.length ? c.allocations.map((a) => (
                <div key={a.cost_centre_id + (a.project_code ?? "")}>
                  {a.cost_centre_code} · {a.cost_centre_name}{a.project_code ? ` · project ${a.project_code}` : ""} · {Number(a.percent)} % · {money(a.amount, a.currency)}
                </div>
              )) : "—"}
            </Row>
          </dl>

          {c.can_decide && c.approval_id && (
            <ActionForm action={decideApproval} className="mt-4 flex flex-col gap-2 border-t pt-4">
              <input type="hidden" name="approval_id" value={c.approval_id} />
              <input name="note" maxLength={500} placeholder="Note (required to reject)" aria-label="Decision note" className={`${inputClass} w-full`} />
              <div className="flex gap-2">
                <button name="decision" value="approve" className="rounded-lg bg-green-700 px-3 py-1.5 text-white">Approve</button>
                <button name="decision" value="reject" className="rounded-lg bg-red-700 px-3 py-1.5 text-white">Reject</button>
              </div>
            </ActionForm>
          )}
          {c.can_withdraw && c.approval_id && (
            <ActionForm action={withdrawApproval} className="mt-4 border-t pt-4">
              <input type="hidden" name="approval_id" value={c.approval_id} />
              <Submit tone="plain">Withdraw request</Submit>
            </ActionForm>
          )}
        </section>
      )}

      {b.can_pay && options.length > 0 && (
        <section className="max-w-2xl rounded-lg border border-amber-300 bg-amber-50 p-4">
          <h2 className="mb-2 font-semibold">Payment still needed</h2>
          <p className="mb-2">The company account could not cover this trip automatically. Pay now before the fare expires ({when(b.offer_expires_at)} UTC).</p>
          <ActionForm action={pay} className="flex flex-col gap-2">
            <input type="hidden" name="booking_id" value={b.id} />
            <input type="hidden" name="action_key" value={newActionKey()} />
            {options.map((o, i) => (
              <label key={o.method} className="flex items-center gap-2">
                <input type="radio" name="method" value={o.method} defaultChecked={i === 0} />
                <span className="w-56">{METHOD_LABEL[o.method] ?? o.method}</span>
                <span className="font-medium">{money(o.amount, b.currency)}</span>
              </label>
            ))}
            <div><Submit>Pay</Submit></div>
          </ActionForm>
        </section>
      )}

      <section className="flex max-w-4xl flex-col gap-3">
        <h2 className="font-semibold">Itinerary</h2>
        {b.items.map((i) => (
          <div key={i.sequence} className="rounded-lg border p-3">
            <JourneyRow journey={i} />
            <div className="mt-1 text-xs text-slate-500">{i.fare_brand} · {i.refundable ? "refundable" : "non-refundable"}</div>
          </div>
        ))}
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Traveller</h2>
        {b.passengers.map((p) => (
          <div key={p.id}>{p.title ? `${p.title.toUpperCase()} ` : ""}{p.given_name} {p.family_name}
            {p.document_number_masked ? ` · passport ${p.document_number_masked}` : ""}{p.ticket_number ? ` · ticket ${p.ticket_number}` : ""}</div>
        ))}
      </section>
      <section>
        <h2 className="mb-2 font-semibold">History</h2>
        {b.history.map((h, i) => <div key={i}>{when(h.occurred_at)} · {h.to_status.replaceAll("_", " ")}{h.reason ? ` · ${h.reason}` : ""}</div>)}
      </section>

      {b.can_cancel && b.status !== "pending_approval" && (
        <ActionForm action={cancelBooking} className="flex items-center gap-2">
          <input type="hidden" name="booking_id" value={b.id} />
          <input type="hidden" name="action_key" value={newActionKey()} />
          <input name="reason" placeholder="Reason" className={inputClass} />
          <Submit tone="danger">Cancel trip</Submit>
        </ActionForm>
      )}
    </div>
  );
}
