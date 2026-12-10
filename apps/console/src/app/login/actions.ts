"use server";

import { createSupabaseServerClient } from "@flyzenia/web-core/server";
import { redirect } from "next/navigation";

export interface SignInState {
  error?: string;
}

export async function signIn(_: SignInState, formData: FormData): Promise<SignInState> {
  const supabase = await createSupabaseServerClient();
  const { error } = await supabase.auth.signInWithPassword({
    email: String(formData.get("email") ?? "").trim(),
    password: String(formData.get("password") ?? ""),
  });
  if (error) return { error: error.message };
  redirect("/");
}

export async function signOut(): Promise<void> {
  const supabase = await createSupabaseServerClient();
  await supabase.auth.signOut();
  redirect("/login");
}
