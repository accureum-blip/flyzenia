"use server";

import type { Schemas } from "@flyzenia/web-core/server";
import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { type FormState, problem, required, text } from "@/lib/forms";

const places = (v: string | null | undefined) =>
  (v ?? "").split(/[\s,]+/).map((x) => x.trim().toUpperCase()).filter(Boolean);

/** A date-time field from the form; the form labels it UTC. */
const instant = (v: string | null | undefined) => (v ? new Date(`${v}:00Z`).toISOString() : null);

export async function createPromotion(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const products = form.getAll("products").map(String) as NonNullable<Schemas["PromotionIn"]["products"]>;
  const limit = text(form, "per_customer_limit");
  const { error } = await api.POST("/v1/admin/promotions", {
    body: {
      code: form.get("automatic") === "on" ? null : (text(form, "code")?.toUpperCase() ?? null),
      name: required(form, "name") ?? "",
      description: text(form, "description") ?? null,
      kind: String(form.get("kind")) as "percent" | "fixed",
      value: required(form, "value") ?? "0",
      currency: text(form, "currency")?.toUpperCase() ?? null,
      max_discount: text(form, "max_discount") ?? null,
      min_spend: text(form, "min_spend") ?? null,
      products: products.length ? products : undefined,
      origins: places(text(form, "origins")),
      destinations: places(text(form, "destinations")),
      travel_from: text(form, "travel_from") ?? null,
      travel_to: text(form, "travel_to") ?? null,
      starts_at: instant(text(form, "starts_at")),
      ends_at: instant(text(form, "ends_at")),
      max_redemptions: text(form, "max_redemptions") ? Number(text(form, "max_redemptions")) : null,
      per_customer_limit: limit === "0" || limit === null ? null : Number(limit ?? 1),
      first_booking_only: form.get("first_booking_only") === "on",
      featured: form.get("featured") === "on",
    },
  });
  if (error) return problem(error);
  refresh();
  return { ok: "Created" };
}

export async function updatePromotion(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const body: Schemas["PromotionUpdate"] = {};
  const status = text(form, "status");
  if (status) body.status = status as "active" | "paused";
  const featured = text(form, "featured");
  if (featured) body.featured = featured === "true";
  if (form.get("end_now") === "1") body.ends_at = new Date(Date.now() + 1000).toISOString();
  const { error } = await api.PATCH("/v1/admin/promotions/{promotion_id}", {
    params: { path: { promotion_id: String(form.get("promotion_id")) } },
    body,
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}
