"use server";

import { createSupabaseServerClient, serverApi } from "@flyzenia/web-core/server";
import { redirect } from "next/navigation";
import { crmSite, refusal } from "@/lib/site";

export interface SignInState {
  error?: string;
}

export async function signIn(_: SignInState, formData: FormData): Promise<SignInState> {
  const supabase = await createSupabaseServerClient();
  const { data: signedIn, error } = await supabase.auth.signInWithPassword({
    email: String(formData.get("email") ?? "").trim(),
    password: String(formData.get("password") ?? ""),
  });
  if (error) return { error: error.message };
  // Only this CRM's own team signs in here (the platform's on the main website, an agency's on its website).
  const api = await serverApi({ accessToken: signedIn.session.access_token });
  const [{ data: me }, site] = await Promise.all([api.GET("/v1/me"), crmSite()]);
  const refused = me ? refusal(me, site) : "Your account could not be loaded.";
  if (refused) {
    await supabase.auth.signOut({ scope: "local" });
    return { error: refused };
  }
  // A user with an authenticator app finishes signing in with a code (session goes aal1 -> aal2).
  const { data: aal } = await supabase.auth.mfa.getAuthenticatorAssuranceLevel();
  if (aal?.nextLevel === "aal2" && aal.currentLevel !== "aal2") redirect("/auth/mfa");
  // Only same-site paths (never "//host" or a full URL).
  const next = String(formData.get("next") ?? "");
  redirect(/^\/(?![\/\\])/.test(next) ? next : "/");
}

export async function signOut(): Promise<void> {
  const supabase = await createSupabaseServerClient();
  await supabase.auth.signOut();
  redirect("/login");
}
