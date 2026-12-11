import type { Schemas } from "@flyzenia/web-core/server";
import { Field, inputClass } from "@/components/action-form";

/** Shared fields of the add/edit employee forms. */
export function EmployeeFields({ setup, employees, e }: {
  setup: Schemas["SetupOut"]; employees: Schemas["EmployeeOut"][]; e?: Schemas["EmployeeOut"];
}) {
  const active = <T extends { status: string }>(xs: T[]) => xs.filter((x) => x.status === "active");
  return (
    <>
      <Field label="Work email"><input name="email" type="email" required defaultValue={e?.email} className={inputClass} /></Field>
      <Field label="Title">
        <select name="title" defaultValue={e?.title ?? ""} className={inputClass}>
          <option value="">—</option>
          {["mr", "ms", "mrs", "mx", "dr", "miss"].map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
      </Field>
      <Field label="Given name (as on passport)"><input name="given_name" required defaultValue={e?.given_name} className={inputClass} /></Field>
      <Field label="Family name"><input name="family_name" required defaultValue={e?.family_name} className={inputClass} /></Field>
      <Field label="Date of birth"><input name="date_of_birth" type="date" defaultValue={e?.date_of_birth ?? ""} className={inputClass} /></Field>
      <Field label="Gender">
        <select name="gender" defaultValue={e?.gender ?? "unspecified"} className={inputClass}>
          <option value="unspecified">Unspecified</option><option value="female">Female</option><option value="male">Male</option>
        </select>
      </Field>
      <Field label="Nationality (2 letters)"><input name="nationality" maxLength={2} defaultValue={e?.nationality ?? ""} className={`${inputClass} uppercase`} /></Field>
      <Field label={e?.document_number_masked ? `Passport number (stored: ${e.document_number_masked}; leave empty to keep)` : "Passport number"}>
        <input name="document_number" autoComplete="off" className={inputClass} />
      </Field>
      <Field label="Passport expiry"><input name="document_expiry" type="date" defaultValue={e?.document_expiry ?? ""} className={inputClass} /></Field>
      <Field label="Employee number"><input name="employee_number" defaultValue={e?.employee_number ?? ""} className={inputClass} /></Field>
      <Field label="Job title"><input name="job_title" defaultValue={e?.job_title ?? ""} className={inputClass} /></Field>
      <Field label="Department">
        <select name="department_id" defaultValue={e?.department_id ?? ""} className={inputClass}>
          <option value="">—</option>
          {active(setup.departments).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
        </select>
      </Field>
      <Field label="Cost centre (overrides the department's)">
        <select name="cost_centre_id" defaultValue={e?.own_cost_centre_id ?? ""} className={inputClass}>
          <option value="">Department&apos;s</option>
          {active(setup.cost_centres).map((c) => <option key={c.id} value={c.id}>{c.code} · {c.name}</option>)}
        </select>
      </Field>
      <Field label="Travel policy (overrides the department's)">
        <select name="policy_id" defaultValue={e?.own_policy_id ?? ""} className={inputClass}>
          <option value="">Department&apos;s or company default</option>
          {active(setup.policies).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </Field>
      <Field label="Line manager">
        <select name="manager_employee_id" defaultValue={e?.manager_employee_id ?? ""} className={inputClass}>
          <option value="">—</option>
          {employees.filter((m) => m.id !== e?.id).map((m) => <option key={m.id} value={m.id}>{m.given_name} {m.family_name}</option>)}
        </select>
      </Field>
    </>
  );
}
