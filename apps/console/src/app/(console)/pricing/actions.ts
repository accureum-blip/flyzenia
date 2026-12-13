"use server";

import type { Schemas } from "@flyzenia/web-core/server";
import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { type FormState, problem, required, text } from "@/lib/forms";

/** Rule fields shared by profile rules and agency markups (see RuleFields). */
function ruleBody(form: FormData): Schemas["RuleIn"] {
  const cond = (k: string) => text(form, `cond_${k}`) ?? null;
  const upper = (k: string) => cond(k)?.toUpperCase() ?? null;
  return {
    name: required(form, "name") ?? "",
    product: "flight",   // partner (B2B) pricing covers flights; partners book hotels, cars and cruises later
    percent: text(form, "percent") ?? "0",
    fixed_amount: text(form, "fixed_amount") ?? "0",
    per_passenger: form.get("per_passenger") === "on",
    priority: Number(text(form, "priority") ?? 100),
    conditions: {
      origin: upper("origin"),
      destination: upper("destination"),
      carrier: upper("carrier"),
      cabin: cond("cabin") as Schemas["RuleConditions"]["cabin"],
      fare_brand: cond("fare_brand"),
      provider: cond("provider"),
    },
    effective_from: text(form, "effective_from") ?? null,
    effective_to: text(form, "effective_to") ?? null,
  };
}

export async function createProfile(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/pricing-profiles", {
    body: { name: required(form, "name") ?? "", description: text(form, "description") ?? null },
  });
  if (error || !data) return problem(error);
  redirect(`/pricing/${data.id}`);
}

export async function updateProfile(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const status = text(form, "status");
  const { error } = await api.PATCH("/v1/admin/pricing-profiles/{profile_id}", {
    params: { path: { profile_id: String(form.get("profile_id")) } },
    body: {
      name: text(form, "name") ?? null,
      description: text(form, "description") ?? null,
      status: (status as "active" | "archived" | null) ?? null,
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

export async function addProfileRule(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/pricing-profiles/{profile_id}/rules", {
    params: { path: { profile_id: String(form.get("profile_id")) }, query: { currency: String(form.get("currency") ?? "GBP") } },
    body: { ...ruleBody(form), kind: String(form.get("kind")) as Schemas["ProfileRuleIn"]["kind"] },
  });
  refresh();
  return error ? problem(error) : { ok: "Rule added" };
}

export async function endProfileRule(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/pricing-profiles/{profile_id}/rules/{rule_id}/end", {
    params: { path: { profile_id: String(form.get("profile_id")), rule_id: String(form.get("rule_id")) } },
  });
  refresh();
  return error ? problem(error) : { ok: "Ended" };
}

export async function assignProfile(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PUT("/v1/admin/partners/{partner_id}/pricing-profile", {
    params: { path: { partner_id: String(form.get("partner_id")) } },
    body: { pricing_profile_id: text(form, "pricing_profile_id") ?? null },
  });
  refresh();
  return error ? problem(error) : { ok: "Pricing profile saved" };
}

export async function addMarkup(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/markups", { body: ruleBody(form) });
  refresh();
  return error ? problem(error) : { ok: "Markup added; it applies to new searches" };
}

export async function endMarkup(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/markups/{rule_id}/end", {
    params: { path: { rule_id: String(form.get("rule_id")) } },
  });
  refresh();
  return error ? problem(error) : { ok: "Ended" };
}
