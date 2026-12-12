"use server";

import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { type FormState, problem, text } from "@/lib/forms";

type Scope = "search" | "bookings.read" | "bookings.write" | "bookings.cancel";
type EventType = "booking.confirmed" | "booking.ticketed" | "booking.cancelled" | "booking.failed"
  | "booking.payment_failed" | "booking.expired";

const client = (form: FormData) => ({ client_id: String(form.get("client_id")) });
const ips = (form: FormData) => String(form.get("allowed_ips") ?? "").split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);

// ------------------------------------------------------------------ staff --
export async function createClient(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/api-clients", {
    params: { header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: {
      partner_id: String(form.get("partner_id")), name: String(form.get("name") ?? ""),
      contact_email: String(form.get("contact_email") ?? ""), plan_code: String(form.get("plan_code") ?? ""),
      allowed_ips: ips(form),
    },
  });
  if (error || !data) return problem(error);
  redirect(`/api-clients/${data.id}`);
}

export async function suspendClient(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/api-clients/{client_id}/suspend", {
    params: { path: client(form) }, body: { reason: String(form.get("reason") ?? "") },
  });
  refresh();
  return error ? problem(error) : { ok: "Suspended: every key is blocked" };
}

export async function reactivateClient(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/api-clients/{client_id}/reactivate", { params: { path: client(form) } });
  refresh();
  return error ? problem(error) : { ok: "Reactivated" };
}

export async function changeApiPlan(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.PUT("/v1/admin/api-clients/{client_id}/subscription", {
    params: { path: client(form) }, body: { plan_code: String(form.get("plan_code")) },
  });
  refresh();
  return error || !data ? problem(error) : { ok: `Now on ${data.plan_name} from ${data.starts_on}` };
}

export async function createApiPlan(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const searches = String(form.get("searches_per_day") ?? "").trim();
  const { error } = await api.POST("/v1/admin/api-plans", {
    body: {
      code: String(form.get("code") ?? "").toLowerCase(), name: String(form.get("name") ?? ""),
      description: text(form, "description") ?? null, currency: String(form.get("currency") ?? "").toUpperCase(),
      monthly_fee: String(form.get("monthly_fee") || "0"), included_requests: Number(form.get("included_requests") || 0),
      overage_per_1000: String(form.get("overage_per_1000") || "0"), booking_fee: String(form.get("booking_fee") || "0"),
      requests_per_minute: Number(form.get("requests_per_minute") || 60),
      searches_per_day: searches ? Number(searches) : null,
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Plan added" };
}

export async function toggleApiPlan(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/admin/api-plans/{plan_id}", {
    params: { path: { plan_id: String(form.get("plan_id")) } }, body: { is_active: form.get("active") === "true" },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

export async function runApiBills(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const id = String(form.get("api_client_id") ?? "");
  const { data, error } = await api.POST("/v1/admin/api-bills/run", {
    body: { month: String(form.get("month")), api_client_id: id || null },
  });
  refresh();
  if (error || !data) return problem(error);
  return { ok: data.length ? `Issued ${data.map((b) => b.bill_number).join(", ")}` : "Nothing new to bill" };
}

export async function apiBillPaid(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/api-bills/{bill_id}/paid", {
    params: { path: { bill_id: String(form.get("bill_id")) } }, body: { reference: String(form.get("reference") ?? "") },
  });
  refresh();
  return error ? problem(error) : { ok: "Payment recorded" };
}

// ------------------------------------------------- staff and partner admins --
export async function updateClient(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/api-clients/{client_id}", {
    params: { path: client(form) },
    body: { contact_email: text(form, "contact_email") ?? undefined, allowed_ips: ips(form) },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

export async function createKey(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const expires = String(form.get("expires_on") ?? "");
  const { data, error } = await api.POST("/v1/api-clients/{client_id}/keys", {
    params: { path: client(form) },
    body: { name: String(form.get("name") ?? ""), scopes: form.getAll("scopes").map(String) as Scope[],
            expires_on: expires || null, environment: form.get("environment") === "test" ? "test" : "live" },
  });
  refresh();
  return error || !data ? problem(error) : { ok: `Key ${data.prefix}… created`, secret: data.key };
}

export async function revokeKey(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/api-clients/{client_id}/keys/{key_id}/revoke", {
    params: { path: { ...client(form), key_id: String(form.get("key_id")) } },
  });
  refresh();
  return error ? problem(error) : { ok: "Key revoked" };
}

export async function addWebhook(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/api-clients/{client_id}/webhooks", {
    params: { path: client(form) },
    body: { url: String(form.get("url") ?? ""), description: text(form, "description") ?? null,
            events: form.getAll("events").map(String) as EventType[] },
  });
  refresh();
  return error || !data ? problem(error) : { ok: "Endpoint added. Its signing secret:", secret: data.secret };
}

export async function webhookAction(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const path = { ...client(form), endpoint_id: String(form.get("endpoint_id")) };
  const op = String(form.get("op"));
  if (op === "test") {
    const { data, error } = await api.POST("/v1/api-clients/{client_id}/webhooks/{endpoint_id}/test", { params: { path } });
    refresh();
    return error || !data ? problem(error) : { ok: "Ping queued; see deliveries" };
  }
  if (op === "rotate") {
    const { data, error } = await api.POST("/v1/api-clients/{client_id}/webhooks/{endpoint_id}/rotate-secret", { params: { path } });
    refresh();
    return error || !data ? problem(error) : { ok: "New signing secret:", secret: data.secret };
  }
  if (op === "delete") {
    const { error } = await api.DELETE("/v1/api-clients/{client_id}/webhooks/{endpoint_id}", { params: { path } });
    refresh();
    return error ? problem(error) : { ok: "Endpoint deleted" };
  }
  const { error } = await api.PATCH("/v1/api-clients/{client_id}/webhooks/{endpoint_id}", {
    params: { path }, body: { status: op === "enable" ? "active" : "disabled" },
  });
  refresh();
  return error ? problem(error) : { ok: op === "enable" ? "Enabled" : "Disabled" };
}

export async function retryDelivery(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/api-clients/{client_id}/deliveries/{delivery_id}/retry", {
    params: { path: { ...client(form), delivery_id: String(form.get("delivery_id")) } },
  });
  refresh();
  return error ? problem(error) : { ok: "Queued again" };
}

// --------------------------------------------------------------- requests --
/** Partner admin: ask for a new API client or a plan change. */
export async function requestApiAccess(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const kind = String(form.get("kind")) as "new_client" | "plan_change";
  const { error } = await api.POST("/v1/partner/api-requests", {
    body: {
      kind, plan_code: String(form.get("plan_code") ?? ""), note: text(form, "note") ?? null,
      api_client_id: kind === "plan_change" ? String(form.get("api_client_id")) : null,
      client_name: kind === "new_client" ? text(form, "client_name") ?? null : null,
      contact_email: kind === "new_client" ? text(form, "contact_email") ?? null : null,
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Request sent. We will email you when it has been decided." };
}

export async function withdrawApiRequest(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/api-requests/{request_id}/withdraw", {
    params: { path: { request_id: String(form.get("request_id")) } },
  });
  refresh();
  return error ? problem(error) : { ok: "Request withdrawn" };
}

/** Staff: approve (creates the client or changes the plan) or decline. */
export async function decideApiRequest(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const approve = form.get("approve") === "1";
  const { data, error } = await api.POST("/v1/admin/api-requests/{request_id}/decision", {
    params: { path: { request_id: String(form.get("request_id")) } },
    body: { approve, note: text(form, "note") ?? null },
  });
  refresh();
  return error || !data ? problem(error) : { ok: `Request ${data.status}` };
}
