"use server";

import { serverApi, type ApiProblem } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { type FormState, problem } from "@/lib/forms";

export async function cancelBooking(_: { error?: string }, form: FormData): Promise<{ error?: string }> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/bookings/{booking_id}/cancel", {
    params: { path: { booking_id: String(form.get("booking_id")) },
              header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: { reason: String(form.get("reason") || "cancelled by operations") },
  });
  refresh();
  return error ? { error: (error as ApiProblem).detail ?? "Cancellation failed" } : {};
}

export async function acceptScheduleChange(_: { error?: string }, form: FormData): Promise<{ error?: string }> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/bookings/{booking_id}/schedule-changes/{change_id}/accept", {
    params: { path: { booking_id: String(form.get("booking_id")), change_id: String(form.get("change_id")) } },
  });
  refresh();
  return error ? { error: (error as ApiProblem).detail ?? "The change could not be accepted" } : {};
}

export async function syncScheduleChanges(_: { error?: string; message?: string }, form: FormData):
  Promise<{ error?: string; message?: string }> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/bookings/{booking_id}/schedule-changes/sync", {
    params: { path: { booking_id: String(form.get("booking_id")) } },
  });
  refresh();
  if (error || !data) return { error: (error as ApiProblem | undefined)?.detail ?? "Could not reach the supplier" };
  return { message: data.new_changes ? `${data.new_changes} new change(s) found` : "No new changes" };
}

/** Agency desk: a payment link for the customer (emailed, or returned to copy). */
export async function sendPaymentLink(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const email = form.get("email") === "true";
  const { data, error } = await api.POST("/v1/tenants/{tenant_id}/desk/bookings/{booking_id}/payment-link", {
    params: { path: { tenant_id: String(form.get("tenant_id")), booking_id: String(form.get("booking_id")) } },
    body: { email },
  });
  if (error || !data) return problem(error);
  return { ok: data.emailed_to ? `Sent to ${data.emailed_to}` : "Copy the link and send it to the customer", link: data.url };
}
