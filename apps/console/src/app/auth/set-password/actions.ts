"use server";

import { createSupabaseServerClient, serverApi } from "@flyzenia/web-core/server";
import { redirect } from "next/navigation";
import type { FormState } from "@/lib/forms";

export async function setPassword(_: FormState, form: FormData): Promise<FormState> {
  const password = String(form.get("password") ?? "");
  if (password !== String(form.get("confirm") ?? "")) return { error: "The passwords do not match" };
  const supabase = await createSupabaseServerClient();
  const { error } = await supabase.auth.updateUser({ password });
  if (error) return { error: error.message };

  // Accepting is safe to repeat; people without a pending invitation just continue to the console.
  const api = await serverApi();
  const { response } = await api.POST("/v1/partner/invitations/accept");
  redirect(response.ok ? "/company" : "/");
}
