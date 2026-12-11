"use server";

import { serverApi, type ApiProblem } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { type FormState, problem } from "@/lib/forms";

type State = { error?: string };
const fail = (e: unknown) => ({ error: (e as ApiProblem).detail ?? (e as ApiProblem).title ?? "Request failed" });

export async function toggleProvider(_: State, form: FormData): Promise<State> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/admin/providers/{provider_id}", {
    params: { path: { provider_id: String(form.get("provider_id")) } },
    body: { is_enabled: form.get("is_enabled") === "true" },
  });
  refresh();
  return error ? fail(error) : {};
}

export async function upsertSetting(_: State, form: FormData): Promise<State> {
  const api = await serverApi();
  const { error } = await api.PUT("/v1/admin/providers/{provider_id}/settings", {
    params: { path: { provider_id: String(form.get("provider_id")) } },
    body: {
      scope_type: String(form.get("scope_type")) as "channel",
      scope_value: String(form.get("scope_value")).trim(),
      is_enabled: form.get("is_enabled") === "true",
      priority: Number(form.get("priority") || 100),
    },
  });
  refresh();
  return error ? fail(error) : {};
}

export async function deleteSetting(_: State, form: FormData): Promise<State> {
  const api = await serverApi();
  const { error } = await api.DELETE("/v1/admin/providers/{provider_id}/settings/{setting_id}", {
    params: { path: { provider_id: String(form.get("provider_id")), setting_id: String(form.get("setting_id")) } },
  });
  refresh();
  return error ? fail(error) : {};
}

export async function refreshScores(_: FormState, form: FormData): Promise<FormState> {
  void form;
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/providers/performance/refresh");
  refresh();
  return error ? problem(error) : { ok: "Scores recomputed" };
}

export async function setRoutingMode(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PUT("/v1/admin/providers/performance/mode", {
    body: {
      mode: String(form.get("mode")) as "priority" | "performance",
      window_minutes: Number(form.get("window_minutes")), min_calls: Number(form.get("min_calls")),
      pause_below: String(form.get("pause_below")), degraded_below: String(form.get("degraded_below")),
      latency_target_ms: Number(form.get("latency_target_ms")),
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

// ------------------------------------------------------------------ API connections
const VALUE_PREFIX = "v_";

/** Connection values from `v_<key>` inputs. Blank secrets are left out (they keep the stored value). */
function connectionValues(form: FormData, secretKeys: string[]): Record<string, string> {
  const values: Record<string, string> = {};
  for (const [name, raw] of form.entries()) {
    if (!name.startsWith(VALUE_PREFIX)) continue;
    const key = name.slice(VALUE_PREFIX.length);
    const value = String(raw).trim();
    if (secretKeys.includes(key) && value === "") continue;
    values[key] = value;
  }
  return values;
}

const secretsOf = (form: FormData) => String(form.get("secret_keys") ?? "").split(",").filter(Boolean);

export async function createConnection(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/providers", {
    body: {
      code: String(form.get("code") ?? "").trim().toLowerCase(),
      name: String(form.get("name") ?? "").trim(),
      adapter: String(form.get("adapter")),
      environment: String(form.get("environment") ?? "test") as "test" | "production",
      timeout_ms: Number(form.get("timeout_ms") || 20000),
      is_enabled: form.get("is_enabled") === "on",
      channels: form.getAll("channels").map(String) as ("b2c" | "b2b" | "white_label" | "api")[],
      values: connectionValues(form, secretsOf(form)),
    },
  });
  refresh();
  return error ? problem(error) : { ok: `Connection "${data?.name}" added. Test it, then enable it for channels.` };
}

export async function updateConnection(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PUT("/v1/admin/providers/{provider_id}/connection", {
    params: { path: { provider_id: String(form.get("provider_id")) } },
    body: {
      name: String(form.get("name") ?? "").trim() || null,
      environment: String(form.get("environment") ?? "test") as "test" | "production",
      values: connectionValues(form, secretsOf(form)),
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Connection saved" };
}

export async function testConnection(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/providers/{provider_id}/test", {
    params: { path: { provider_id: String(form.get("provider_id")) } },
  });
  if (error || !data) return problem(error);
  return data.ok ? { ok: `${data.message} (${data.latency_ms} ms)` } : { error: `${data.message} (${data.latency_ms} ms)` };
}

export async function ackMessages(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const ids = form.getAll("message_id").map(Number).filter(Number.isFinite);
  if (!ids.length) return { error: "Select at least one message" };
  const { error } = await api.POST("/v1/admin/providers/{provider_id}/messages/ack", {
    params: { path: { provider_id: String(form.get("provider_id")) } },
    body: { ids },
  });
  refresh();
  return error ? problem(error) : { ok: `${ids.length} message(s) marked as read` };
}
