import type { Schemas } from "@flyzenia/web-core/server";
import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { money } from "@/lib/format";
import { Loading } from "../../desk/ui";
import { addCostCentre, editCostCentre, saveDepartment, savePolicy, saveRule } from "../actions";
import { CABINS, cabinLabel, NotCorporate } from "../ui";

export default function SetupPage() {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Travel policies &amp; set-up</h1>
      <Suspense fallback={<Loading />}><Setup /></Suspense>
    </div>
  );
}

type Setup = Schemas["SetupOut"];

async function Setup() {
  const api = await serverApi();
  const { data: s, error } = await api.GET("/v1/corporate/setup");
  if (!s) return <NotCorporate error={error} />;
  if (!s.can_manage) return <p className="text-sm text-red-600">Only travel managers can change the company&apos;s travel set-up.</p>;
  return (
    <div className="flex flex-col gap-10 text-sm">
      <p className="text-slate-600">{s.company_name} · amounts in {s.currency}</p>
      <Policies s={s} />
      <Rules s={s} />
      <Departments s={s} />
      <CostCentres s={s} />
    </div>
  );
}

function Policies({ s }: { s: Setup }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">Travel policies</h2>
      <p className="text-slate-500">Trips outside a policy can still be booked with a business reason; approval rules decide who signs them off.</p>
      {s.policies.map((p) => (
        <details key={p.id} className="max-w-4xl rounded-lg border p-3">
          <summary className="cursor-pointer">
            <span className="font-medium">{p.name}</span>{p.is_default && " (company default)"}{p.status !== "active" && ` · ${p.status}`}
            <span className="text-slate-500"> · up to {cabinLabel(p.max_cabin)}
              {p.long_haul_minutes ? `, ${cabinLabel(p.long_haul_max_cabin)} from ${p.long_haul_minutes / 60} h` : ""}
              {p.max_fare_amount ? ` · max ${money(p.max_fare_amount, p.currency)}` : ""}
              {p.min_advance_days ? ` · ${p.min_advance_days} days ahead` : ""}
              {p.refundable_only ? " · refundable only" : ""}
              {p.blocked_carriers.length ? ` · not ${p.blocked_carriers.join(", ")}` : ""}</span>
          </summary>
          <PolicyForm p={p} />
        </details>
      ))}
      <details className="max-w-4xl rounded-lg border p-3">
        <summary className="cursor-pointer font-medium">Add a policy</summary>
        <PolicyForm />
      </details>
    </section>
  );
}

function PolicyForm({ p }: { p?: Schemas["PolicyOut"] }) {
  return (
    <ActionForm action={savePolicy} className="mt-3 grid grid-cols-3 gap-3">
      {p && <input type="hidden" name="id" value={p.id} />}
      <Field label="Name"><input name="name" required defaultValue={p?.name} className={inputClass} /></Field>
      <Field label="Highest cabin">
        <select name="max_cabin" defaultValue={p?.max_cabin ?? "economy"} className={inputClass}>
          {CABINS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </Field>
      <Field label="Max fare per traveller"><input name="max_fare_amount" type="number" min="1" step="0.01" defaultValue={p?.max_fare_amount ?? ""} className={inputClass} /></Field>
      <Field label="Long-haul from (minutes)"><input name="long_haul_minutes" type="number" min="60" max="1440" defaultValue={p?.long_haul_minutes ?? ""} className={inputClass} /></Field>
      <Field label="Long-haul highest cabin">
        <select name="long_haul_max_cabin" defaultValue={p?.long_haul_max_cabin ?? "premium_economy"} className={inputClass}>
          {CABINS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </Field>
      <Field label="Book at least (days ahead)"><input name="min_advance_days" type="number" min="0" max="365" defaultValue={p?.min_advance_days ?? ""} className={inputClass} /></Field>
      <Field label="Blocked airlines (codes)"><input name="blocked_carriers" defaultValue={p?.blocked_carriers.join(", ")} placeholder="e.g. VK, QY" className={inputClass} /></Field>
      <Field label="Notes"><input name="notes" defaultValue={p?.notes ?? ""} className={inputClass} /></Field>
      {p && (
        <Field label="Status">
          <select name="status" defaultValue={p.status} className={inputClass}>
            <option value="active">Active</option><option value="archived">Archived</option>
          </select>
        </Field>
      )}
      <label className="flex items-center gap-2"><input type="checkbox" name="refundable_only" defaultChecked={p?.refundable_only} /> Refundable fares only</label>
      <label className="flex items-center gap-2"><input type="checkbox" name="is_default" defaultChecked={p?.is_default} /> Company default</label>
      <div className="col-span-3"><Submit>{p ? "Save policy" : "Add policy"}</Submit></div>
    </ActionForm>
  );
}

const TRIGGER: Record<string, string> = { always: "Every trip", out_of_policy: "Out-of-policy trips", amount_over: "Trips over an amount" };
const APPROVER: Record<string, string> = {
  line_manager: "The traveller's line manager", department_approver: "The department's approver",
  user: "A named person", any_approver: "Any company approver",
};

function Rules({ s }: { s: Setup }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">Approval rules</h2>
      <p className="text-slate-500">
        The first matching rule (lowest priority number; a department&apos;s own rule wins a tie) picks the approver.
        Trips no rule matches are booked straight away. Nobody approves their own trip.
      </p>
      {s.approval_rules.map((r) => (
        <details key={r.id} className="max-w-4xl rounded-lg border p-3">
          <summary className="cursor-pointer">
            <span className="font-medium">{r.priority}. {r.name}</span>{r.status !== "active" && ` · ${r.status}`}
            <span className="text-slate-500"> · {TRIGGER[r.trigger]}{r.amount_threshold ? ` (${money(r.amount_threshold, r.currency)})` : ""}
              {" → "}{r.approver === "user" ? r.approver_name : APPROVER[r.approver]} · {r.department_name ?? "all departments"}</span>
          </summary>
          <RuleForm s={s} r={r} />
        </details>
      ))}
      <details className="max-w-4xl rounded-lg border p-3">
        <summary className="cursor-pointer font-medium">Add a rule</summary>
        <RuleForm s={s} />
      </details>
    </section>
  );
}

function RuleForm({ s, r }: { s: Setup; r?: Schemas["ApprovalRuleOut"] }) {
  const approvers = s.users.filter((u) => u.can_approve);
  return (
    <ActionForm action={saveRule} className="mt-3 grid grid-cols-3 gap-3">
      {r && <input type="hidden" name="id" value={r.id} />}
      <Field label="Name"><input name="name" required defaultValue={r?.name} className={inputClass} /></Field>
      <Field label="Applies to">
        <select name="department_id" defaultValue={r?.department_id ?? ""} className={inputClass}>
          <option value="">All departments</option>
          {s.departments.filter((d) => d.status === "active").map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
        </select>
      </Field>
      <Field label="Priority (lower first)"><input name="priority" type="number" min="1" max="1000" defaultValue={r?.priority ?? 100} className={inputClass} /></Field>
      <Field label="When">
        <select name="trigger" defaultValue={r?.trigger ?? "out_of_policy"} className={inputClass}>
          {Object.entries(TRIGGER).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </Field>
      <Field label="Amount (for “over an amount”)"><input name="amount_threshold" type="number" min="1" step="0.01" defaultValue={r?.amount_threshold ?? ""} className={inputClass} /></Field>
      <div />
      <Field label="Approved by">
        <select name="approver" defaultValue={r?.approver ?? "line_manager"} className={inputClass}>
          {Object.entries(APPROVER).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </Field>
      <Field label="Named person (for “a named person”)">
        <select name="approver_user_id" defaultValue={r?.approver_user_id ?? ""} className={inputClass}>
          <option value="">—</option>
          {approvers.map((u) => <option key={u.user_id} value={u.user_id}>{u.name} · {u.email}</option>)}
        </select>
      </Field>
      {r ? (
        <Field label="Status">
          <select name="status" defaultValue={r.status} className={inputClass}>
            <option value="active">Active</option><option value="archived">Archived</option>
          </select>
        </Field>
      ) : <div />}
      <div className="col-span-3"><Submit>{r ? "Save rule" : "Add rule"}</Submit></div>
    </ActionForm>
  );
}

function Departments({ s }: { s: Setup }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">Departments</h2>
      {s.departments.length > 0 && (
        <table className="max-w-4xl">
          <thead>
            <tr className="text-left text-slate-500"><th className="pr-4">Name</th><th className="pr-4">Cost centre</th><th className="pr-4">Policy</th><th className="pr-4">Approver</th><th className="pr-4">People</th><th>Status</th></tr>
          </thead>
          <tbody>
            {s.departments.map((d) => (
              <tr key={d.id} className="border-t">
                <td className="py-1.5 pr-4">{d.name}</td><td className="pr-4">{d.cost_centre_code ?? "—"}</td>
                <td className="pr-4">{d.policy_name ?? "company default"}</td><td className="pr-4">{d.approver_name ?? "—"}</td>
                <td className="pr-4">{d.employee_count}</td><td>{d.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {s.departments.map((d) => (
        <details key={d.id} className="max-w-4xl rounded-lg border p-3">
          <summary className="cursor-pointer">Edit {d.name}</summary>
          <DepartmentForm s={s} d={d} />
        </details>
      ))}
      <details className="max-w-4xl rounded-lg border p-3">
        <summary className="cursor-pointer font-medium">Add a department</summary>
        <DepartmentForm s={s} />
      </details>
    </section>
  );
}

function DepartmentForm({ s, d }: { s: Setup; d?: Schemas["DepartmentOut"] }) {
  return (
    <ActionForm action={saveDepartment} className="mt-3 grid grid-cols-3 gap-3">
      {d && <input type="hidden" name="id" value={d.id} />}
      <Field label="Name"><input name="name" required defaultValue={d?.name} className={inputClass} /></Field>
      <Field label="Cost centre">
        <select name="cost_centre_id" defaultValue={d?.cost_centre_id ?? ""} className={inputClass}>
          <option value="">—</option>
          {s.cost_centres.filter((c) => c.status === "active").map((c) => <option key={c.id} value={c.id}>{c.code} · {c.name}</option>)}
        </select>
      </Field>
      <Field label="Travel policy">
        <select name="policy_id" defaultValue={d?.policy_id ?? ""} className={inputClass}>
          <option value="">Company default</option>
          {s.policies.filter((p) => p.status === "active").map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </Field>
      <Field label="Department approver">
        <select name="approver_user_id" defaultValue={d?.approver_user_id ?? ""} className={inputClass}>
          <option value="">—</option>
          {s.users.filter((u) => u.can_approve).map((u) => <option key={u.user_id} value={u.user_id}>{u.name}</option>)}
        </select>
      </Field>
      {d && (
        <Field label="Status">
          <select name="status" defaultValue={d.status} className={inputClass}>
            <option value="active">Active</option><option value="closed">Closed</option>
          </select>
        </Field>
      )}
      <div className="col-span-3"><Submit>{d ? "Save department" : "Add department"}</Submit></div>
    </ActionForm>
  );
}

function CostCentres({ s }: { s: Setup }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">Cost centres</h2>
      {s.cost_centres.map((c) => (
        <ActionForm key={c.id} action={editCostCentre} className="flex items-center gap-2">
          <input type="hidden" name="id" value={c.id} />
          <span className="w-24 font-mono">{c.code}</span>
          <input name="name" defaultValue={c.name} aria-label={`Name of ${c.code}`} className={`${inputClass} w-64`} />
          <select name="status" defaultValue={c.status} aria-label={`Status of ${c.code}`} className={inputClass}>
            <option value="active">Active</option><option value="closed">Closed</option>
          </select>
          <Submit tone="plain">Save</Submit>
        </ActionForm>
      ))}
      <ActionForm action={addCostCentre} className="flex items-end gap-2">
        <Field label="Code"><input name="code" required pattern="[A-Za-z0-9._\-]{1,30}" className={`${inputClass} w-32`} /></Field>
        <Field label="Name"><input name="name" required minLength={2} className={`${inputClass} w-64`} /></Field>
        <Submit>Add cost centre</Submit>
      </ActionForm>
    </section>
  );
}
