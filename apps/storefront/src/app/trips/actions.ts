"use server";

import { serverApi, type ApiProblem } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";

export interface TripActionState {
  error?: string;
}

export async function retryPayment(_: TripActionState, form: FormData): Promise<TripActionState> {
  const api = await serverApi({ storefront: true });
  const { error } = await api.POST("/v1/bookings/{booking_id}/payments", {
    params: { path: { booking_id: String(form.get("booking_id")) },
              header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: { method: "card", payment_token: String(form.get("payment_token")) },
  });
  refresh();
  return error ? { error: (error as ApiProblem).detail ?? "Payment could not be processed." } : {};
}

export async function cancelTrip(_: TripActionState, form: FormData): Promise<TripActionState> {
  const api = await serverApi({ storefront: true });
  const { error } = await api.POST("/v1/bookings/{booking_id}/cancel", {
    params: { path: { booking_id: String(form.get("booking_id")) },
              header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: { reason: "cancelled by customer" },
  });
  refresh();
  return error ? { error: (error as ApiProblem).detail ?? "Cancellation failed." } : {};
}

export async function acceptScheduleChange(_: TripActionState, form: FormData): Promise<TripActionState> {
  const api = await serverApi({ storefront: true });
  const { error } = await api.POST("/v1/bookings/{booking_id}/schedule-changes/{change_id}/accept", {
    params: { path: { booking_id: String(form.get("booking_id")), change_id: String(form.get("change_id")) } },
  });
  refresh();
  return error ? { error: (error as ApiProblem).detail ?? "The change could not be accepted." } : {};
}

export async function payBalance(_: TripActionState, form: FormData): Promise<TripActionState> {
  const api = await serverApi({ storefront: true });
  const { data, error } = await api.POST("/v1/bookings/{booking_id}/balance-payment", {
    params: { path: { booking_id: String(form.get("booking_id")) },
              header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: { payment_token: String(form.get("payment_token")) },
  });
  refresh();
  if (error) return { error: (error as ApiProblem).detail ?? "Payment could not be processed." };
  const last = data.payments.at(-1);
  return last?.status === "failed" ? { error: `Payment declined: ${last.failure_message ?? "try another card"}` } : {};
}
