"use server";

import { createSupabaseServerClient } from "@flyzenia/web-core/server";
import { redirect } from "next/navigation";
import { currentTenant } from "@/lib/tenant";

export interface AuthFormState {
  error?: string;
  message?: string;
}

/** Only same-site relative paths are allowed as post-login destinations. */
function safeNext(formData: FormData): string {
  const next = String(formData.get("next") ?? "/");
  return next.startsWith("/") && !next.startsWith("//") ? next : "/";
}

function credentials(formData: FormData) {
  return {
    email: String(formData.get("email") ?? "").trim(),
    password: String(formData.get("password") ?? ""),
  };
}

export async function signIn(_: AuthFormState, formData: FormData): Promise<AuthFormState> {
  const supabase = await createSupabaseServerClient();
  const { error } = await supabase.auth.signInWithPassword(credentials(formData));
  if (error) return { error: error.message };
  redirect(safeNext(formData));
}

export async function signUp(_: AuthFormState, formData: FormData): Promise<AuthFormState> {
  const supabase = await createSupabaseServerClient();
  const tenant = await currentTenant();
  const { error, data } = await supabase.auth.signUp({
    ...credentials(formData),
    options: {
      // The database only honours this for active brands; staff roles are never self-assigned.
      data: { full_name: String(formData.get("full_name") ?? ""), tenant_code: tenant?.code },
    },
  });
  if (error) return { error: error.message };
  if (!data.session) return { message: "Check your email to confirm your account." };
  redirect(safeNext(formData));
}

export async function signOut(): Promise<void> {
  const supabase = await createSupabaseServerClient();
  await supabase.auth.signOut();
  redirect("/");
}
