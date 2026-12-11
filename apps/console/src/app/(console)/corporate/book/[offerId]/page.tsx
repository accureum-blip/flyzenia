import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { JourneyRow } from "@/components/journey";
import { money, when } from "@/lib/format";
import { DeskRefused, Loading, one, Row, type Query } from "../../../desk/ui";
import { bookTrip } from "../../actions";
import { NotCorporate, Violations } from "../../ui";

export default function CorporateOfferPage({ params, searchParams }: PageProps<"/corporate/book/[offerId]">) {
  return (
    <Suspense fallback={<Loading />}>
      <Offer params={params} searchParams={searchParams} />
    </Suspense>
  );
}

const PAYMENT: Record<string, string> = {
  credit: "Charged to the company's credit account",
  wallet: "Paid from the company wallet",
  card: "Needs a card payment after booking",
};

async function Offer({ params, searchParams }: { params: Promise<{ offerId: string }>; searchParams: Promise<Query> }) {
  const { offerId } = await params;
  const employeeParam = one(await searchParams, "employee");
  const api = await serverApi();
  const [{ data: me, error: meError }, { data: o, error }] = await Promise.all([
    api.GET("/v1/corporate/me"),
    // Re-prices with the airline: the total shown is what the trip is checked against.
    api.GET("/v1/flights/offers/{offer_id}", { params: { path: { offer_id: offerId } } }),
  ]);
  if (!me) return <NotCorporate error={meError} />;
  if (!o) {
    const code = (error as { code?: string } | undefined)?.code;
    if (code === "mfa_required" || code === "partner_inactive") return <DeskRefused error={error} />;
    return <p className="text-sm">This offer has expired. <Link href="/corporate/book" className="font-medium text-indigo-600 hover:underline">Search again</Link>.</p>;
  }
  const employeeId = employeeParam ?? me.employee?.id;
  return (
    <div className="flex flex-col gap-6 text-sm">
      <h1 className="text-2xl font-semibold">Selected flights</h1>
      <section className="flex max-w-4xl flex-col gap-3 rounded-lg border p-4">
        {o.journeys.map((j, i) => <JourneyRow key={i} journey={j} />)}
        <div className="flex justify-between">
          <span className="text-slate-500">{o.fare.brand} · {o.fare.refundable ? "refundable" : "non-refundable"} · offer held until {when(o.expires_at)} UTC</span>
          <span className="text-lg font-semibold">{money(o.price.total_amount, o.price.currency)}</span>
        </div>
        {o.price_changed && (
          <p role="alert" className="text-amber-700">
            The airline changed the price from {money(o.previous_total, o.price.currency)} to {money(o.price.total_amount, o.price.currency)}.
          </p>
        )}
      </section>

      {me.can_book_for_others && (
        <Suspense fallback={<Loading />}><EmployeePicker offerId={offerId} selected={employeeId} /></Suspense>
      )}
      {employeeId ? (
        <Check offerId={offerId} employeeId={employeeId} total={o.price.total_amount} />
      ) : (
        <p className="text-slate-600">Choose who is travelling.</p>
      )}
    </div>
  );
}

async function EmployeePicker({ offerId, selected }: { offerId: string; selected: string | undefined }) {
  const api = await serverApi();
  const { data } = await api.GET("/v1/corporate/employees");
  if (!data?.length) return <p className="text-slate-500">No employees yet. <Link href="/corporate/employees" className="font-medium text-indigo-600 hover:underline">Add one</Link>.</p>;
  return (
    <form action={`/corporate/book/${offerId}`} className="flex items-end gap-2">
      <Field label="Traveller">
        <select name="employee" defaultValue={selected} className={inputClass}>
          {data.map((e) => (
            <option key={e.id} value={e.id}>{e.given_name} {e.family_name} · {e.email}{e.department_name ? ` · ${e.department_name}` : ""}</option>
          ))}
        </select>
      </Field>
      <button className="rounded-lg border px-3 py-1.5">Check policy</button>
    </form>
  );
}

async function Check({ offerId, employeeId, total }: { offerId: string; employeeId: string; total: string }) {
  const api = await serverApi();
  const [{ data: c, error }, { data: setup }] = await Promise.all([
    api.POST("/v1/corporate/policy-check", { body: { offer_id: offerId, employee_id: employeeId } }),
    api.GET("/v1/corporate/setup"),
  ]);
  if (!c) return <p className="text-red-600">{(error as { detail?: string } | undefined)?.detail ?? "Could not check this trip."}</p>;
  const centres = (setup?.cost_centres ?? []).filter((cc) => cc.status === "active");
  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <section className={`rounded-lg border p-4 ${c.in_policy ? "border-green-300 bg-green-50" : "border-amber-300 bg-amber-50"}`}>
        <h2 className="mb-2 font-semibold">{c.in_policy ? "Within travel policy" : "Outside travel policy"}</h2>
        <dl className="grid grid-cols-[10rem_1fr] gap-y-1">
          <Row label="Traveller">{c.employee_name}</Row>
          <Row label="Policy">{c.policy_name ?? "none"}</Row>
          <Row label="Check"><Violations items={c.violations} /></Row>
          <Row label="Approval">
            {c.approval_required
              ? `Needed (${c.approval_rule}) from ${c.approver_name ?? "any company approver"}`
              : "Not needed: the trip is booked straight away"}
          </Row>
          <Row label="Payment">{PAYMENT[c.payment] ?? c.payment}</Row>
        </dl>
      </section>

      <section>
        <h2 className="mb-3 font-semibold">{c.approval_required ? "Request approval" : "Book"}</h2>
        <ActionForm action={bookTrip} className="flex flex-col gap-4">
          <input type="hidden" name="offer_id" value={offerId} />
          <input type="hidden" name="employee_id" value={employeeId} />
          <input type="hidden" name="expected_total" value={total} />
          <input type="hidden" name="action_key" value={newActionKey()} />
          <Field label={c.in_policy ? "Business reason (optional)" : "Business reason (required: why is this exception needed?)"}>
            <textarea name="reason" required={!c.in_policy} maxLength={500} rows={2} className={inputClass} />
          </Field>
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-slate-600">Cost allocation (leave empty to charge the traveller&apos;s cost centre; split lines must total 100 %)</legend>
            {[0, 1, 2].map((i) => (
              <div key={i} className="flex gap-2">
                <select name={`a${i}_cost_centre_id`} defaultValue="" className={inputClass} aria-label={`Cost centre ${i + 1}`}>
                  <option value="">—</option>
                  {centres.map((cc) => <option key={cc.id} value={cc.id}>{cc.code} · {cc.name}</option>)}
                </select>
                <input name={`a${i}_percent`} type="number" min="0.01" max="100" step="0.01" placeholder="%" aria-label={`Percent ${i + 1}`} className={`${inputClass} w-24`} />
                <input name={`a${i}_project_code`} placeholder="Project (optional)" aria-label={`Project ${i + 1}`} className={`${inputClass} w-48`} />
              </div>
            ))}
          </fieldset>
          <div className="flex items-center gap-3">
            <Submit>{c.approval_required ? "Send for approval" : `Book for ${money(total, c.currency)}`}</Submit>
            <span className="text-xs text-slate-500">If the airline&apos;s price changes, reload this page to see the new total.</span>
          </div>
        </ActionForm>
      </section>
    </div>
  );
}
