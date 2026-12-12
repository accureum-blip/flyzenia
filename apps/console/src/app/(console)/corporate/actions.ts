"use server";

import type { Schemas } from "@flyzenia/web-core/server";
import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { type FormState, problem, required, text } from "@/lib/forms";

type Cabin = Schemas["PolicyIn"]["max_cabin"];

/** Allocation rows a0_…, a1_…: rows without a cost centre are ignored; none at all means the employee's default. */
function allocationsFrom(form: FormData): Schemas["AllocationIn"][] | null {
  const out: Schemas["AllocationIn"][] = [];
  for (let i = 0; i < 10; i++) {
    const cc = text(form, `a${i}_cost_centre_id`);
    if (!cc) continue;
    out.push({ cost_centre_id: cc, percent: String(form.get(`a${i}_percent`) ?? "0"), project_code: text(form, `a${i}_project_code`) ?? null });
  }
  return out.length ? out : null;
}

export async function bookTrip(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/corporate/trips", {
    params: { header: { "Idempotency-Key": `${form.get("action_key")}:${form.get("expected_total")}` } },
    body: {
      offer_id: String(form.get("offer_id")),
      expected_total: String(form.get("expected_total")),
      employee_id: text(form, "employee_id") ?? null,
      reason: text(form, "reason") ?? null,
      allocations: allocationsFrom(form),
    },
  });
  if (error || !data) {
    const p = error as { code?: string; new_total?: string };
    if (p?.code === "price_changed" && p.new_total) {
      return { error: "The airline's price has changed. Check the new total and book again.", newTotal: p.new_total };
    }
    return problem(error);
  }
  redirect(`/corporate/trips/${data.id}`);
}

export async function decideApproval(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const decision = String(form.get("decision")) as "approve" | "reject";
  const { error } = await api.POST("/v1/corporate/approvals/{approval_id}/decision", {
    params: { path: { approval_id: String(form.get("approval_id")) } },
    body: { decision, note: text(form, "note") ?? null },
  });
  refresh();
  if (error) return problem(error);
  return { ok: decision === "approve" ? "Approved: the trip is being paid on account and booked." : "Rejected; the traveller has been told." };
}

export async function withdrawApproval(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/corporate/approvals/{approval_id}/withdraw", {
    params: { path: { approval_id: String(form.get("approval_id")) } },
  });
  refresh();
  return error ? problem(error) : { ok: "Request withdrawn; the held booking is cancelled." };
}

// ---------------------------------------------------------------- approval cover --
export async function addDelegation(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const ends = required(form, "ends_on");
  const starts = text(form, "starts_on");
  const { error } = await api.POST("/v1/corporate/delegations", {
    body: {
      delegate_user_id: required(form, "delegate_user_id") ?? "",
      delegator_user_id: text(form, "delegator_user_id") ?? null,
      starts_at: starts ? `${starts}T00:00:00Z` : null,
      ends_at: `${ends}T23:59:59Z`,
      note: text(form, "note") ?? null,
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Cover set up; requests now reach them too." };
}

export async function endDelegation(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/corporate/delegations/{delegation_id}/end", {
    params: { path: { delegation_id: String(form.get("delegation_id")) } },
  });
  refresh();
  return error ? problem(error) : { ok: "Cover ended" };
}

// ------------------------------------------------------------------ employees --
function employeeBody(form: FormData): Schemas["EmployeeIn"] {
  return {
    email: required(form, "email") ?? "",
    title: (text(form, "title") ?? null) as Schemas["EmployeeIn"]["title"],
    given_name: required(form, "given_name") ?? "",
    family_name: required(form, "family_name") ?? "",
    date_of_birth: text(form, "date_of_birth") ?? null,
    gender: (text(form, "gender") ?? "unspecified") as Schemas["EmployeeIn"]["gender"],
    nationality: text(form, "nationality")?.toUpperCase() ?? null,
    document_number: text(form, "document_number") ?? null,
    document_expiry: text(form, "document_expiry") ?? null,
    employee_number: text(form, "employee_number") ?? null,
    job_title: text(form, "job_title") ?? null,
    department_id: text(form, "department_id") ?? null,
    cost_centre_id: text(form, "cost_centre_id") ?? null,
    policy_id: text(form, "policy_id") ?? null,
    manager_employee_id: text(form, "manager_employee_id") ?? null,
    link_user: true,
  };
}

export async function addEmployee(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/corporate/employees", { body: employeeBody(form) });
  if (error || !data) return problem(error);
  redirect(`/corporate/employees/${data.id}`);
}

export async function editEmployee(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PUT("/v1/corporate/employees/{employee_id}", {
    params: { path: { employee_id: String(form.get("employee_id")) } },
    body: { ...employeeBody(form), status: (text(form, "status") ?? "active") as "active" | "inactive" },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

// ---------------------------------------------------------------------- set-up --
export async function addCostCentre(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/corporate/cost-centres", {
    body: { code: required(form, "code") ?? "", name: required(form, "name") ?? "" },
  });
  refresh();
  return error ? problem(error) : { ok: "Cost centre added" };
}

export async function editCostCentre(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/corporate/cost-centres/{cost_centre_id}", {
    params: { path: { cost_centre_id: String(form.get("id")) } },
    body: { name: required(form, "name") ?? null, status: (text(form, "status") ?? null) as "active" | "closed" | null },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

function policyBody(form: FormData): Schemas["PolicyIn"] {
  const longHaul = text(form, "long_haul_minutes");
  return {
    name: required(form, "name") ?? "",
    is_default: form.get("is_default") === "on",
    max_cabin: String(form.get("max_cabin") ?? "economy") as Cabin,
    long_haul_minutes: longHaul ? Number(longHaul) : null,
    long_haul_max_cabin: longHaul ? (String(form.get("long_haul_max_cabin")) as Cabin) : null,
    max_fare_amount: text(form, "max_fare_amount") ?? null,
    min_advance_days: text(form, "min_advance_days") ? Number(form.get("min_advance_days")) : null,
    refundable_only: form.get("refundable_only") === "on",
    blocked_carriers: (text(form, "blocked_carriers") ?? "").split(/[\s,]+/).filter(Boolean),
    notes: text(form, "notes") ?? null,
  };
}

export async function savePolicy(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const id = text(form, "id");
  const { error } = id
    ? await api.PUT("/v1/corporate/policies/{policy_id}", {
        params: { path: { policy_id: id } },
        body: { ...policyBody(form), status: (text(form, "status") ?? "active") as "active" | "archived" },
      })
    : await api.POST("/v1/corporate/policies", { body: policyBody(form) });
  refresh();
  return error ? problem(error) : { ok: id ? "Policy saved" : "Policy added" };
}

export async function saveDepartment(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const id = text(form, "id");
  const body = {
    name: required(form, "name") ?? "",
    cost_centre_id: text(form, "cost_centre_id") ?? null,
    policy_id: text(form, "policy_id") ?? null,
    approver_user_id: text(form, "approver_user_id") ?? null,
  };
  const { error } = id
    ? await api.PUT("/v1/corporate/departments/{department_id}", {
        params: { path: { department_id: id } },
        body: { ...body, status: (text(form, "status") ?? "active") as "active" | "closed" },
      })
    : await api.POST("/v1/corporate/departments", { body });
  refresh();
  return error ? problem(error) : { ok: id ? "Department saved" : "Department added" };
}

export async function saveRule(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const id = text(form, "id");
  const trigger = String(form.get("trigger")) as Schemas["ApprovalRuleIn"]["trigger"];
  const approver = String(form.get("approver")) as Schemas["ApprovalRuleIn"]["approver"];
  const body: Schemas["ApprovalRuleIn"] = {
    name: required(form, "name") ?? "",
    department_id: text(form, "department_id") ?? null,
    trigger,
    amount_threshold: trigger === "amount_over" ? text(form, "amount_threshold") ?? null : null,
    approver,
    approver_user_id: approver === "user" ? text(form, "approver_user_id") ?? null : null,
    priority: Number(form.get("priority") ?? 100),
  };
  const { error } = id
    ? await api.PUT("/v1/corporate/approval-rules/{rule_id}", {
        params: { path: { rule_id: id } },
        body: { ...body, status: (text(form, "status") ?? "active") as "active" | "archived" },
      })
    : await api.POST("/v1/corporate/approval-rules", { body });
  refresh();
  return error ? problem(error) : { ok: id ? "Rule saved" : "Rule added" };
}
