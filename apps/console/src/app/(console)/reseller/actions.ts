"use server";

import type { Schemas } from "@flyzenia/web-core/server";
import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { type FormState, problem, required, text } from "@/lib/forms";
import { parseOverrides } from "@/lib/terms";

/** Terms from the shared TermsFields; a badly written override line comes back as the error. */
function termsFrom(form: FormData): Schemas["ResellerTermsIn"] | string {
  const { overrides, error } = parseOverrides(String(form.get("overrides") ?? ""));
  if (error) return error;
  return {
    markup_percent: text(form, "markup_percent") ?? "0",
    markup_fixed: text(form, "markup_fixed") ?? "0",
    per_passenger: form.get("per_passenger") !== "booking",
    note: text(form, "note") ?? null,
    overrides,
  };
}

export async function setTerms(_: FormState, form: FormData): Promise<FormState> {
  const terms = termsFrom(form);
  if (typeof terms === "string") return { error: terms };
  const api = await serverApi();
  const { error } = await api.PUT("/v1/reseller/downstream/{partner_id}/terms", {
    params: { path: { partner_id: String(form.get("partner_id")) } },
    body: terms,
  });
  refresh();
  return error ? problem(error) : { ok: "New terms saved; they apply to new searches." };
}

export async function setAccountReference(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/reseller/downstream/{partner_id}", {
    params: { path: { partner_id: String(form.get("partner_id")) } },
    body: { account_reference: text(form, "account_reference") ?? null },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

export async function referPartner(_: FormState, form: FormData): Promise<FormState> {
  const terms = termsFrom(form);
  if (typeof terms === "string") return { error: terms };
  const api = await serverApi();
  const { error } = await api.POST("/v1/reseller/downstream", {
    body: {
      relationship_type: String(form.get("relationship_type")) as Schemas["DownstreamCreate"]["relationship_type"],
      legal_name: required(form, "legal_name") ?? "",
      trading_name: text(form, "trading_name") ?? null,
      country: (text(form, "country") ?? "").toUpperCase(),
      contact_name: required(form, "contact_name") ?? "",
      contact_email: required(form, "contact_email") ?? "",
      contact_phone: text(form, "contact_phone") ?? null,
      registration_number: text(form, "registration_number") ?? null,
      account_reference: text(form, "account_reference") ?? null,
      message: text(form, "message") ?? null,
      allow_branding: form.get("allow_branding") === "on",
      terms,
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Referred. The platform team will verify the company and invite its owner." };
}

export async function setBranding(_: FormState, form: FormData): Promise<FormState> {
  const allowed = form.get("allow_branding") === "true";
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/reseller/downstream/{partner_id}", {
    params: { path: { partner_id: String(form.get("partner_id")) } },
    body: { allow_branding: allowed },
  });
  refresh();
  return error ? problem(error)
    : { ok: allowed ? "Allowed: they can now set their own brand." : "Withdrawn: their customers see your brand again." };
}
