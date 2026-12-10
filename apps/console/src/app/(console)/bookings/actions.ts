"use server";

import { serverApi, type ApiProblem } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";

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
