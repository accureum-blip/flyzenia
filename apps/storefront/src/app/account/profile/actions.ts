"use server";

import { type ApiProblem, serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";

export interface FormResult {
  error?: string;
  ok?: string;
}

function problem(e: unknown, fallback: string): FormResult {
  const p = e as ApiProblem & { errors?: { loc?: string[] }[] };
  const field = p?.errors?.[0]?.loc?.at(-1);
  return { error: field ? `Please check the ${String(field).replace(/_/g, " ")}.` : p?.detail ?? fallback };
}

export async function saveProfile(_: FormResult, form: FormData): Promise<FormResult> {
  const api = await serverApi({ storefront: true });
  const phone = String(form.get("phone") ?? "").trim();
  const { error } = await api.PATCH("/v1/me", {
    body: { full_name: String(form.get("full_name") ?? ""), phone: phone || null },
  });
  refresh();
  return error ? problem(error, "Your details could not be saved.") : { ok: "Your details are saved." };
}

export async function changePassword(_: FormResult, form: FormData): Promise<FormResult> {
  const next = String(form.get("new_password") ?? "");
  if (next !== String(form.get("confirm") ?? "")) return { error: "The new passwords do not match." };
  const api = await serverApi({ storefront: true });
  const { error } = await api.POST("/v1/me/password", {
    body: { current_password: String(form.get("current_password") ?? ""), new_password: next },
  });
  return error ? problem(error, "Your password could not be changed.") : { ok: "Password changed. We have emailed you to confirm." };
}
