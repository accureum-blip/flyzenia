"use server";

import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { type FormState, problem, text } from "@/lib/forms";

type Kind = "metasearch" | "affiliate" | "campaign";
const channel = (form: FormData) => ({ channel_id: String(form.get("channel_id")) });
const num = (form: FormData, name: string) => {
  const v = text(form, name);
  return v === null || v === undefined ? undefined : Number(v);
};

export async function createChannel(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/marketing/channels", {
    params: { header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: {
      code: String(form.get("code") ?? "").trim(), name: String(form.get("name") ?? "").trim(),
      kind: String(form.get("kind")) as Kind, cpa_percent: String(form.get("cpa_percent") || "0"),
      attribution_days: Number(form.get("attribution_days") || 30), feed_requests_per_minute: 120, max_offers: 20,
    },
  });
  if (error || !data) return problem(error);
  redirect(`/marketing/${data.id}`);
}

export async function updateChannel(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/admin/marketing/channels/{channel_id}", {
    params: { path: channel(form) },
    body: {
      name: text(form, "name") ?? undefined, cpa_percent: text(form, "cpa_percent") ?? undefined,
      attribution_days: num(form, "attribution_days"), feed_requests_per_minute: num(form, "feed_requests_per_minute"),
      max_offers: num(form, "max_offers"), notes: text(form, "notes"),
      brand_self_serve: form.get("brand_self_serve") === "1",
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

export async function switchChannel(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const on = form.get("is_enabled") === "true";
  const { error } = await api.PUT("/v1/admin/marketing/channels/{channel_id}/enabled", {
    params: { path: channel(form) }, body: { is_enabled: on },
  });
  refresh();
  return error ? problem(error) : { ok: on ? "Channel switched on" : "Channel switched off" };
}

export async function rotateFeedToken(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/marketing/channels/{channel_id}/feed-token", {
    params: { path: channel(form) },
  });
  if (error || !data) return problem(error);
  refresh();
  return { ok: "New feed token issued; the previous one no longer works.", secret: data.feed_token };
}

export async function revokeFeedToken(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.DELETE("/v1/admin/marketing/channels/{channel_id}/feed-token", {
    params: { path: channel(form) },
  });
  refresh();
  return error ? problem(error) : { ok: "Feed token revoked" };
}

export async function setScope(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PUT("/v1/admin/marketing/channels/{channel_id}/scopes", {
    params: { path: channel(form) },
    body: {
      scope_type: String(form.get("scope_type")) as "tenant" | "airport",
      scope_value: String(form.get("scope_value") ?? "").trim(), is_enabled: form.get("is_enabled") === "true",
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

export async function deleteScope(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.DELETE("/v1/admin/marketing/channels/{channel_id}/scopes/{scope_id}", {
    params: { path: { ...channel(form), scope_id: String(form.get("scope_id")) } },
  });
  refresh();
  return error ? problem(error) : {};
}

export async function createCampaign(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/marketing/channels/{channel_id}/campaigns", {
    params: { path: channel(form) },
    body: {
      code: String(form.get("code") ?? "").trim(), name: String(form.get("name") ?? "").trim(),
      starts_on: text(form, "starts_on") ?? null, ends_on: text(form, "ends_on") ?? null,
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Campaign added" };
}

export async function toggleCampaign(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/admin/marketing/channels/{channel_id}/campaigns/{campaign_id}", {
    params: { path: { ...channel(form), campaign_id: String(form.get("campaign_id")) } },
    body: { is_active: form.get("is_active") === "true" },
  });
  refresh();
  return error ? problem(error) : {};
}

export async function makeLink(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/marketing/channels/{channel_id}/links", {
    params: { path: channel(form) },
    body: {
      tenant_id: String(form.get("tenant_id") ?? "").trim(), campaign_id: text(form, "campaign_id") ?? null,
      path: text(form, "path") ?? "/", origin: text(form, "origin")?.toUpperCase() ?? null,
      destination: text(form, "destination")?.toUpperCase() ?? null,
      departure_date: text(form, "departure_date") ?? null, return_date: text(form, "return_date") ?? null,
    },
  });
  if (error || !data) return problem(error);
  return { ok: "Link created", link: data.url };
}

/** Brand admin: switch a marketing channel on or off for their storefront (or back to the platform setting). */
export async function setBrandChannel(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const choice = String(form.get("choice"));
  const { data, error } = await api.PUT("/v1/tenants/{tenant_id}/marketing/channels/{channel_id}", {
    params: { path: { tenant_id: String(form.get("tenant_id")), channel_id: String(form.get("channel_id")) } },
    body: { opted_in: choice === "on" ? true : choice === "off" ? false : null },
  });
  refresh();
  return error || !data ? problem(error) : { ok: `${data.name} is ${data.active ? "advertising" : "not advertising"} your storefront` };
}
