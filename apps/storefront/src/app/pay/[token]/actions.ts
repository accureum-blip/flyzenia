"use server";

import { serverApi, type ApiProblem } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";

export interface PayState {
  error?: string;
}

/** Pay from a payment link the agency sent: no sign-in, the link is the key. */
export async function payByLink(_: PayState, form: FormData): Promise<PayState> {
  const api = await serverApi({ storefront: true });
  const { error, response } = await api.POST("/v1/pay/{token}", {
    params: { path: { token: String(form.get("token")) } },
    body: { payment_token: String(form.get("payment_token")) },
  });
  refresh();
  if (response.status === 429) return { error: "Too many attempts. Please wait a few minutes and try again." };
  return error ? { error: (error as ApiProblem).detail ?? "Payment could not be processed." } : {};
}
