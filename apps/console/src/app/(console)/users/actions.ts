"use server";

import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { type FormState, problem } from "@/lib/forms";

export async function inviteStaff(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/users", {
    params: { header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: {
      email: String(form.get("email") ?? "").trim(),
      full_name: String(form.get("full_name") ?? "").trim(),
      role_code: String(form.get("role_code") ?? ""),
    },
  });
  if (error || !data) return problem(error);
  redirect(`/users/${data.id}?invited=1`);
}

export async function setAccountStatus(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const user_id = String(form.get("user_id"));
  const active = form.get("active") === "true";
  const { error } = active
    ? await api.POST("/v1/admin/users/{user_id}/reactivate", { params: { path: { user_id } } })
    : await api.POST("/v1/admin/users/{user_id}/suspend", { params: { path: { user_id } } });
  refresh();
  return error ? problem(error) : { ok: active ? "Account reactivated" : "Account suspended" };
}

export async function grantRole(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/role-assignments", {
    params: { header: { "Idempotency-Key": newActionKey() } },
    body: { user_id: String(form.get("user_id")), role_code: String(form.get("role_code")), scope_type: "platform" },
  });
  refresh();
  return error ? problem(error) : { ok: "Role granted" };
}

export async function revokeRole(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.DELETE("/v1/admin/role-assignments/{assignment_id}", {
    params: { path: { assignment_id: String(form.get("assignment_id")) } },
  });
  refresh();
  return error ? problem(error) : { ok: "Role revoked" };
}
