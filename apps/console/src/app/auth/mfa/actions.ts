"use server";

import { createSupabaseServerClient } from "@flyzenia/web-core/server";
import { redirect } from "next/navigation";
import type { FormState } from "@/lib/forms";

/** Verify a code from the user's authenticator app; the session becomes aal2. */
export async function verifyMfa(_: FormState, form: FormData): Promise<FormState> {
  const supabase = await createSupabaseServerClient();
  const { data: factors, error } = await supabase.auth.mfa.listFactors();
  const factor = factors?.totp[0];
  if (error || !factor) return { error: "No authenticator app is set up for this account." };
  const { error: verifyError } = await supabase.auth.mfa.challengeAndVerify({
    factorId: factor.id, code: String(form.get("code") ?? "").replace(/\s/g, ""),
  });
  if (verifyError) return { error: "That code is not valid. Check the time on your phone and try again." };
  const next = String(form.get("next") ?? "/");
  redirect(next.startsWith("/") && !next.startsWith("//") ? next : "/");
}
