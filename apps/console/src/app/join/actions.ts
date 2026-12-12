"use server";

import { createSupabaseServerClient, serverApi } from "@flyzenia/web-core/server";
import { redirect } from "next/navigation";
import { problem, type FormState } from "@/lib/forms";

/** Accept the pending invitation, then refresh the session so it carries the partner identity. */
export async function acceptInvitation(): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/invitations/accept");
  if (error) return problem(error);
  const supabase = await createSupabaseServerClient();
  await supabase.auth.refreshSession();
  redirect("/company");
}

export async function declineInvitation(): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/invitations/decline");
  if (error) return problem(error);
  redirect("/join?declined=1");
}
