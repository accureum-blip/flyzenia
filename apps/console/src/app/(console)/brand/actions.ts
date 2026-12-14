"use server";

import type { RuleProduct } from "@/lib/products";
import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { type FormState, problem, text } from "@/lib/forms";
import { productList } from "@/lib/products";

const tenant = (form: FormData) => ({ tenant_id: String(form.get("tenant_id")) });
const opt = (form: FormData, name: string) => text(form, name) ?? null;

/** Brand admin (or staff): storefront theme and content. */
export async function saveBranding(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PUT("/v1/tenants/{tenant_id}/branding", {
    params: { path: tenant(form) },
    body: {
      display_name: String(form.get("display_name") ?? ""),
      tagline: opt(form, "tagline"),
      primary_color: String(form.get("primary_color") ?? ""),
      accent_color: String(form.get("accent_color") ?? ""),
      font: String(form.get("font")) as "sans" | "serif" | "rounded",
      hero_heading: opt(form, "hero_heading"),
      hero_text: opt(form, "hero_text"),
      footer_text: opt(form, "footer_text"),
      support_email: opt(form, "support_email"),
      support_phone: opt(form, "support_phone"),
      terms_url: opt(form, "terms_url"),
      privacy_url: opt(form, "privacy_url"),
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved; your website shows it straight away" };
}

export async function uploadLogo(_: FormState, form: FormData): Promise<FormState> {
  const file = form.get("file");
  if (!(file instanceof File) || file.size === 0) return { error: "Choose an image" };
  const upload = new FormData();
  upload.set("file", file, file.name);
  const api = await serverApi();
  const { error } = await api.POST("/v1/tenants/{tenant_id}/branding/logo", {
    params: { path: tenant(form) },
    body: upload as never,
    bodySerializer: (body) => body as unknown as FormData,
  });
  refresh();
  return error ? problem(error) : { ok: "Logo updated" };
}

export async function removeLogo(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.DELETE("/v1/tenants/{tenant_id}/branding/logo", { params: { path: tenant(form) } });
  refresh();
  return error ? problem(error) : { ok: "Logo removed" };
}

export async function saveSettings(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const currencies = String(form.get("currencies") ?? "").split(/[\s,]+/).filter(Boolean).map((c) => c.toUpperCase());
  const { error } = await api.PUT("/v1/tenants/{tenant_id}/settings", {
    params: { path: tenant(form) },
    body: {
      default_currency: String(form.get("default_currency") ?? "").toUpperCase(),
      currencies,
      products: productList(form),
      customer_signup: form.get("customer_signup") === "on",
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Settings saved" };
}

export async function addDomain(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/tenants/{tenant_id}/domains", {
    params: { path: tenant(form) },
    body: { domain: String(form.get("domain") ?? "") },
  });
  refresh();
  return error || !data ? problem(error) : {
    ok: data.status === "requested"
      ? `Asked for ${data.domain}: Flyzenia will review it and email you the DNS records once approved`
      : `Added ${data.domain}: publish the DNS records below, then check`,
  };
}

const domain = (form: FormData) => ({ ...tenant(form), domain_id: String(form.get("domain_id")) });

export async function verifyDomain(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/tenants/{tenant_id}/domains/{domain_id}/verify", { params: { path: domain(form) } });
  refresh();
  if (error || !data) return problem(error);
  return data.status === "verified" ? { ok: `${data.domain} is verified` } : { error: data.last_error ?? "Not verified yet" };
}

export async function checkCertificate(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/tenants/{tenant_id}/domains/{domain_id}/certificate", { params: { path: domain(form) } });
  refresh();
  if (error || !data) return problem(error);
  return data.certificate === "active" || data.certificate === "expiring"
    ? { ok: `Certificate valid until ${data.certificate_expires_at?.slice(0, 10)}` }
    : { error: data.certificate_error ?? "No certificate yet" };
}

/** Brand admin: use a platform-approved supplier or not, and in which order. */
export async function setSupplier(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const priority = text(form, "priority");
  const reset = form.get("reset") === "1";
  const { data, error } = await api.PUT("/v1/tenants/{tenant_id}/suppliers/{provider_id}", {
    params: { path: { ...tenant(form), provider_id: String(form.get("provider_id")) } },
    body: { enabled: form.get("enabled") === "1", priority: priority ? Number(priority) : null, reset },
  });
  refresh();
  if (error || !data) return problem(error);
  return { ok: reset ? `${data.name} uses the platform default again` : `${data.name} ${data.enabled ? "is used" : "is switched off"} (priority ${data.priority})` };
}

export async function makePrimary(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/tenants/{tenant_id}/domains/{domain_id}/primary", { params: { path: domain(form) } });
  refresh();
  return error ? problem(error) : { ok: "Primary domain changed" };
}

export async function removeDomain(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.DELETE("/v1/tenants/{tenant_id}/domains/{domain_id}", { params: { path: domain(form) } });
  refresh();
  return error ? problem(error) : { ok: "Domain removed" };
}

export async function addRule(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/tenants/{tenant_id}/pricing-rules", {
    params: { path: tenant(form) },
    body: {
      kind: String(form.get("kind")) as "markup" | "service_fee",
      product: String(form.get("product") || "flight") as RuleProduct,
      name: String(form.get("name") ?? ""),
      percent: String(form.get("percent") || "0"),
      fixed_amount: String(form.get("fixed_amount") || "0"),
      per_passenger: form.get("per_passenger") === "on",
      priority: Number(form.get("priority") || 10),
      conditions: {
        origin: opt(form, "origin")?.toUpperCase() ?? null,
        destination: opt(form, "destination")?.toUpperCase() ?? null,
        carrier: opt(form, "carrier")?.toUpperCase() ?? null,
        cabin: (opt(form, "cabin") ?? null) as "economy" | "premium_economy" | "business" | "first" | null,
      },
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Rule added; new searches use it" };
}

export async function endRule(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.DELETE("/v1/tenants/{tenant_id}/pricing-rules/{rule_id}", {
    params: { path: { ...tenant(form), rule_id: String(form.get("rule_id")) } },
  });
  refresh();
  return error ? problem(error) : { ok: "Rule stopped" };
}

export async function inviteUser(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/tenants/{tenant_id}/users", {
    params: { path: tenant(form), header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: {
      email: String(form.get("email") ?? ""),
      full_name: String(form.get("full_name") ?? ""),
      role_code: String(form.get("role_code")) as "tenant_admin" | "tenant_staff",
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Invitation sent" };
}

export async function setUserStatus(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const path = { ...tenant(form), user_id: String(form.get("user_id")) };
  const { error } = form.get("active") === "true"
    ? await api.POST("/v1/tenants/{tenant_id}/users/{user_id}/reactivate", { params: { path } })
    : await api.POST("/v1/tenants/{tenant_id}/users/{user_id}/suspend", { params: { path } });
  refresh();
  return error ? problem(error) : { ok: form.get("active") === "true" ? "Reactivated" : "Suspended" };
}

/** Brand admin (or staff): switch the website theme. Logo, colours and text stay unless the theme's colours are asked for. */
export async function chooseTheme(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.PUT("/v1/tenants/{tenant_id}/theme", {
    params: { path: tenant(form) },
    body: { theme_id: String(form.get("theme_id")), use_theme_colours: form.get("use_theme_colours") === "on" },
  });
  refresh();
  return error || !data ? problem(error) : { ok: `Your website now uses ${data.current?.name ?? "the new theme"}` };
}
