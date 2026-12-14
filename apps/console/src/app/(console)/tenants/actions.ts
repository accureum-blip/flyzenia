"use server";

import { type Schemas, serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { type FormState, problem, text } from "@/lib/forms";
import { productList } from "@/lib/products";

const tenant = (form: FormData) => ({ tenant_id: String(form.get("tenant_id")) });

/** Staff: onboard a brand (tenant, subdomain, plan with trial, first administrator). */
export async function createTenant(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/tenants", {
    params: { header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: {
      code: String(form.get("code") ?? "").toLowerCase(),
      name: String(form.get("name") ?? ""),
      legal_name: String(form.get("legal_name") ?? ""),
      contact_email: String(form.get("contact_email") ?? ""),
      default_currency: String(form.get("default_currency") ?? "").toUpperCase(),
      plan_code: String(form.get("plan_code") ?? ""),
      trial_days: Number(form.get("trial_days") || 0),
      admin_email: String(form.get("admin_email") ?? ""),
      admin_name: String(form.get("admin_name") ?? ""),
      theme_ids: form.getAll("theme_ids").map(String),
    },
  });
  if (error || !data) return problem(error);
  redirect(`/tenants/${data.id}`);
}

export async function activateTenant(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/tenants/{tenant_id}/activate", { params: { path: tenant(form) } });
  refresh();
  return error ? problem(error) : { ok: "The brand is live" };
}

export async function suspendTenant(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/tenants/{tenant_id}/suspend", {
    params: { path: tenant(form) }, body: { reason: text(form, "reason") ?? null },
  });
  refresh();
  return error ? problem(error) : { ok: "The storefront is offline" };
}

export async function updateTenant(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/admin/tenants/{tenant_id}", {
    params: { path: tenant(form) },
    body: { name: text(form, "name") ?? null, legal_name: text(form, "legal_name") ?? null, contact_email: text(form, "contact_email") ?? null },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

export async function changePlan(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.PUT("/v1/admin/tenants/{tenant_id}/subscription", {
    params: { path: tenant(form) },
    body: { plan_code: String(form.get("plan_code")), trial_days: Number(form.get("trial_days") || 0) },
  });
  refresh();
  return error || !data ? problem(error) : { ok: `Now on ${data.plan_name} from ${data.starts_on}` };
}

export async function createPlan(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/subscription-plans", {
    body: {
      code: String(form.get("code") ?? "").toLowerCase(),
      name: String(form.get("name") ?? ""),
      description: text(form, "description") ?? null,
      currency: String(form.get("currency") ?? "").toUpperCase(),
      monthly_fee: String(form.get("monthly_fee") || "0"),
      included_bookings: Number(form.get("included_bookings") || 0),
      booking_fee: String(form.get("booking_fee") || "0"),
      sales_percent: String(form.get("sales_percent") || "0"),
      max_custom_domains: Number(form.get("max_custom_domains") || 0),
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Plan added" };
}

export async function togglePlan(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/admin/subscription-plans/{plan_id}", {
    params: { path: { plan_id: String(form.get("plan_id")) } }, body: { is_active: form.get("is_active") === "true" },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

export async function runBills(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/tenant-bills/run", {
    body: { month: String(form.get("month")), tenant_id: text(form, "tenant_id") ?? null },
  });
  refresh();
  if (error || !data) return problem(error);
  return { ok: data.length ? `Issued ${data.map((b) => b.bill_number).join(", ")}` : "Nothing new to bill" };
}

export async function billPaid(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/tenant-bills/{bill_id}/paid", {
    params: { path: { bill_id: String(form.get("bill_id")) } }, body: { reference: String(form.get("reference") ?? "") },
  });
  refresh();
  return error ? problem(error) : { ok: "Payment recorded" };
}

/** Master CRM: the products this agency may sell. Taking one away also takes it off their storefront. */
export async function setAllowedProducts(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PUT("/v1/admin/tenants/{tenant_id}/allowed-products", {
    params: { path: tenant(form) }, body: { allowed_products: productList(form, "allowed_products") },
  });
  refresh();
  return error ? problem(error) : { ok: "Products saved" };
}

/** Master CRM: let this agency use a supplier, or block it. */
export async function setAgencySupplier(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const allowed = form.get("allowed") === "true";
  const { error } = await api.PUT("/v1/admin/tenants/{tenant_id}/suppliers/{provider_id}", {
    params: { path: { ...tenant(form), provider_id: String(form.get("provider_id")) } }, body: { allowed },
  });
  refresh();
  return error ? problem(error) : { ok: allowed ? "Supplier allowed" : "Supplier blocked" };
}

/** Finance: record a payout of an agency's earnings in one currency (open bills that fit are deducted). */
export async function recordPayout(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/tenants/{tenant_id}/payouts", {
    params: { path: tenant(form), header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: { currency: String(form.get("currency")), reference: String(form.get("reference") ?? ""), note: text(form, "note") ?? null },
  });
  refresh();
  if (error || !data) return problem(error);
  const bills = data.bill_numbers.length ? ` after deducting ${data.bill_numbers.join(", ")}` : "";
  return { ok: `${data.payout_number}: ${data.amount} ${data.currency} to send${bills}` };
}

/** Staff: approve an agency's domain request (they are emailed the DNS records). */
export async function approveDomain(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/domain-requests/{domain_id}/approve", {
    params: { path: { domain_id: String(form.get("domain_id")) } }, body: { note: text(form, "note") ?? null },
  });
  refresh();
  return error || !data ? problem(error) : { ok: `${data.domain} approved: the agency has been sent the DNS records` };
}

/** Staff: reject an agency's domain request with a reason they see. */
export async function rejectDomain(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/domain-requests/{domain_id}/reject", {
    params: { path: { domain_id: String(form.get("domain_id")) } }, body: { note: text(form, "note") ?? null },
  });
  refresh();
  return error || !data ? problem(error) : { ok: `${data.domain} rejected` };
}

const STYLE_KEYS = ["primary", "accent", "font", "radius", "surface", "header"] as const;

function stylePatch(form: FormData): Schemas["ThemeStylePatch"] {
  return Object.fromEntries(STYLE_KEYS.map((k) => [k, text(form, k) ?? null])) as Schemas["ThemeStylePatch"];
}

/** Staff: a new theme copied from another, with its own name and style. */
export async function copyTheme(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/themes", {
    body: {
      from_theme_id: String(form.get("from_theme_id")),
      code: String(form.get("code") ?? "").toLowerCase(),
      name: String(form.get("name") ?? ""),
      description: text(form, "description") ?? null,
      style: stylePatch(form),
      grant_all: form.get("grant_all") === "on",
    },
  });
  refresh();
  return error || !data ? problem(error) : { ok: `${data.name} added to the library` };
}

/** Staff: rename, describe, retire or bring back a theme; restyle a copy. */
export async function updateTheme(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const status = text(form, "status") as "active" | "retired" | undefined;
  const body: Schemas["ThemeUpdate"] = status ? { status } : {
    name: text(form, "name") ?? null,
    description: text(form, "description") ?? null,
    ...(form.get("restyle") === "1" ? { style: stylePatch(form) } : {}),
  };
  const { data, error } = await api.PATCH("/v1/admin/themes/{theme_id}", {
    params: { path: { theme_id: String(form.get("theme_id")) } }, body,
  });
  refresh();
  if (error || !data) return problem(error);
  return { ok: status === "retired" ? `${data.name} retired: no longer offered to agencies` : status ? `${data.name} offered again` : "Saved" };
}

/** Staff: which themes an agency may use. */
export async function setTenantThemes(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.PUT("/v1/admin/tenants/{tenant_id}/themes", {
    params: { path: tenant(form) }, body: { theme_ids: form.getAll("theme_ids").map(String) },
  });
  refresh();
  return error || !data ? problem(error) : { ok: `${data.theme_ids.length} themes available to this agency` };
}
