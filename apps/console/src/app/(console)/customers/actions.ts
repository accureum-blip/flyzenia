"use server";

import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { type FormState, problem, text } from "@/lib/forms";

export async function updateCustomer(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const body: Record<string, string | null> = {};
  for (const key of ["full_name", "email", "phone", "notes", "customer_type", "status"]) {
    const v = text(form, key);
    if (v !== undefined) body[key] = v;
  }
  const { error } = await api.PATCH("/v1/admin/customers/{customer_id}", {
    params: { path: { customer_id: String(form.get("customer_id")) } },
    body: body as never,
  });
  refresh();
  return error ? problem(error) : { ok: "Customer saved" };
}
