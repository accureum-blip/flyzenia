"use server";

import { createSupabaseServerClient, serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { type FormState, problem } from "@/lib/forms";

export interface EnrolState extends FormState {
  factorId?: string;
  qrCode?: string;
  secret?: string;
}

/** Start enrolling an authenticator app: returns the QR code to scan. */
export async function startEnrol(_: EnrolState, form: FormData): Promise<EnrolState> {
  const supabase = await createSupabaseServerClient();
  const step = String(form.get("step") ?? "start");
  if (step === "verify") {
    const factorId = String(form.get("factor_id"));
    const { error } = await supabase.auth.mfa.challengeAndVerify({
      factorId, code: String(form.get("code") ?? "").replace(/\s/g, ""),
    });
    if (error) {
      return { error: "That code is not valid; try the next one.", factorId,
               qrCode: String(form.get("qr_code")), secret: String(form.get("secret")) };
    }
    refresh();
    return { ok: "Two-factor authentication is on. You will be asked for a code when you sign in." };
  }
  // Drop abandoned, never-verified enrolments first.
  const { data: factors } = await supabase.auth.mfa.listFactors();
  for (const f of factors?.all ?? []) {
    if (f.status === "unverified") await supabase.auth.mfa.unenroll({ factorId: f.id });
  }
  const { data, error } = await supabase.auth.mfa.enroll({ factorType: "totp", friendlyName: `Authenticator ${new Date().toISOString().slice(0, 16)}` });
  if (error || !data) return { error: error?.message ?? "Could not start enrolment" };
  return { factorId: data.id, qrCode: data.totp.qr_code, secret: data.totp.secret };
}

export async function removeFactor(_: FormState, form: FormData): Promise<FormState> {
  const supabase = await createSupabaseServerClient();
  const { error } = await supabase.auth.mfa.unenroll({ factorId: String(form.get("factor_id")) });
  refresh();
  return error ? { error: `${error.message}. Verify a code first if you signed in without one.` } : { ok: "Removed" };
}

export async function updateProfile(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const phone = String(form.get("phone") ?? "").trim();
  const { error } = await api.PATCH("/v1/me", {
    body: { full_name: String(form.get("full_name") ?? "").trim(), phone: phone || null },
  });
  refresh();
  return error ? problem(error) : { ok: "Profile saved" };
}

export async function changePassword(_: FormState, form: FormData): Promise<FormState> {
  const next = String(form.get("new_password") ?? "");
  if (next !== String(form.get("confirm_password") ?? "")) return { error: "The new passwords do not match" };
  const api = await serverApi();
  const { error } = await api.POST("/v1/me/password", {
    body: { current_password: String(form.get("current_password") ?? ""), new_password: next },
  });
  refresh();
  return error ? problem(error) : { ok: "Password changed. We have emailed you a confirmation." };
}

export async function signOutOthers(): Promise<FormState> {
  const supabase = await createSupabaseServerClient();
  const { error } = await supabase.auth.signOut({ scope: "others" });
  return error ? { error: error.message } : { ok: "Signed out of all other devices" };
}
