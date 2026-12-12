"use server";

import { createSupabaseServerClient } from "@flyzenia/web-core/server";
import { redirect } from "next/navigation";

export interface ClaimState {
  error?: string;
  message?: string;
}

/** A guest keeps their bookings by adding an email and password to the same (anonymous) user. */
export async function createAccountFromGuest(_: ClaimState, form: FormData): Promise<ClaimState> {
  const password = String(form.get("password") ?? "");
  if (password !== String(form.get("confirm") ?? "")) return { error: "The passwords do not match" };
  const supabase = await createSupabaseServerClient();
  const { data, error } = await supabase.auth.updateUser({
    email: String(form.get("email") ?? "").trim(),
    password,
    data: { full_name: String(form.get("full_name") ?? "").trim() || undefined },
  });
  if (error) return { error: error.message };
  // Where email confirmation is on, the address changes once the emailed link is followed.
  if (data.user?.new_email) return { message: `Check ${data.user.new_email} for a link to confirm your account.` };
  await supabase.auth.refreshSession();
  redirect("/trips?account=created");
}
