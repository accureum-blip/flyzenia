"use server";

import { type ApiProblem, serverApi } from "@flyzenia/web-core/server";

export interface ContactState {
  error?: string;
  reference?: string;
}

const CATEGORIES = ["booking_change", "cancellation_refund", "payment", "ticketing", "account", "other"] as const;

export async function sendMessage(_: ContactState, form: FormData): Promise<ContactState> {
  const category = String(form.get("category"));
  const api = await serverApi({ storefront: true });
  const { data, error } = await api.POST("/v1/support/contact", {
    body: {
      name: String(form.get("name") ?? ""),
      email: String(form.get("email") ?? ""),
      subject: String(form.get("subject") ?? ""),
      category: (CATEGORIES as readonly string[]).includes(category) ? category as (typeof CATEGORIES)[number] : "other",
      booking_reference: String(form.get("booking_reference") ?? "").trim() || null,
      message: String(form.get("message") ?? ""),
    },
  });
  if (error || !data) {
    const p = error as ApiProblem & { errors?: { loc?: string[]; msg?: string }[] };
    if (p?.status === 429) return { error: "You have sent several messages already. Please try again in an hour." };
    const field = p?.errors?.[0]?.loc?.at(-1);
    return { error: field ? `Please check the ${String(field).replace("_", " ")} field.` : p?.detail ?? "Your message could not be sent." };
  }
  return { reference: data.reference };
}
