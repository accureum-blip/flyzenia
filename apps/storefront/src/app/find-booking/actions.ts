"use server";

import { serverApi, type ApiProblem, type Schemas } from "@flyzenia/web-core/server";

export interface FindState {
  error?: string;
  booking?: Schemas["BookingOut"];
}

export async function findBooking(_: FindState, form: FormData): Promise<FindState> {
  const api = await serverApi({ storefront: true });
  const { data, error, response } = await api.POST("/v1/bookings/find", {
    body: { reference: String(form.get("reference") ?? "").trim().toUpperCase(), email: String(form.get("email") ?? "").trim() },
  });
  if (data) return { booking: data };
  if (response.status === 429) return { error: "Too many attempts. Please wait a few minutes and try again." };
  if (response.status === 422) return { error: "Check the reference: 8 letters and digits, for example FZ7K2M9Q." };
  return { error: (error as ApiProblem | undefined)?.detail ?? "Something went wrong. Please try again." };
}
