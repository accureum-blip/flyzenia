"use server";

import { serverApi, type ApiProblem } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";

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
