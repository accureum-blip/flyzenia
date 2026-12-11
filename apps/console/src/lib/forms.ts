import type { ApiProblem, Schemas } from "@flyzenia/web-core/server";

/** Result of a form's server action, shown next to the form. */
export interface FormState {
  error?: string;
  ok?: string;
  /** Set when the airline price changed: the form shows it and asks again. */
  newTotal?: string;
  /** A credential shown once (API key, webhook signing secret). */
  secret?: string;
  /** A generated URL to copy (campaign links). */
  link?: string;
}

export function problem(e: unknown): FormState {
  const p = (e ?? {}) as ApiProblem & { problems?: string[]; errors?: { loc: string[]; msg: string }[] };
  if (Array.isArray(p.problems) && p.problems.length) return { error: `${p.detail}: ${p.problems.join("; ")}` };
  if (Array.isArray(p.errors) && p.errors.length) {
    return { error: p.errors.map((x) => `${x.loc.slice(1).join(".")}: ${x.msg}`).join("; ") };
  }
  return { error: p.detail ?? p.title ?? "Request failed" };
}

/** Trimmed text value, or undefined when the field is absent. Empty strings become null (clears the field). */
export function text(form: FormData, name: string): string | null | undefined {
  if (!form.has(name)) return undefined;
  const v = String(form.get(name) ?? "").trim();
  return v === "" ? null : v;
}

/** Like text() but never null: for required fields an empty value means "leave unchanged". */
export function required(form: FormData, name: string): string | undefined {
  return text(form, name) ?? undefined;
}

export function address(form: FormData) {
  return {
    line1: text(form, "address_line1") ?? null,
    line2: text(form, "address_line2") ?? null,
    city: text(form, "address_city") ?? null,
    region: text(form, "address_region") ?? null,
    postal_code: text(form, "address_postal_code") ?? null,
    country: text(form, "address_country")?.toUpperCase() ?? null,
  };
}

/** Invite form body. The role select carries "role:scope"; branch/team come from their own selects. */
export function invitationBody(form: FormData): Schemas["InvitationCreate"] {
  const [role_code, scope_type] = String(form.get("role")).split(":");
  const scope_id = scope_type === "branch" ? text(form, "branch_id") : scope_type === "team" ? text(form, "team_id") : null;
  return {
    email: required(form, "email") ?? "",
    full_name: required(form, "full_name") ?? "",
    job_title: text(form, "job_title") ?? null,
    role_code,
    scope_type: scope_type as "partner" | "branch" | "team",
    scope_id: scope_id ?? null,
  };
}
