"use server";

import { type ApiProblem, serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { redirect } from "next/navigation";

export interface RequestState {
  error?: string;
}

const CATEGORIES = ["booking_change", "cancellation_refund", "payment", "ticketing", "account", "other"] as const;
type Category = (typeof CATEGORIES)[number];

export async function openRequest(_: RequestState, form: FormData): Promise<RequestState> {
  const category = String(form.get("category"));
  const api = await serverApi({ storefront: true });
  const { data, error } = await api.POST("/v1/support/tickets", {
    body: {
      subject: String(form.get("subject") ?? ""),
      priority: "normal",
      category: (CATEGORIES as readonly string[]).includes(category) ? category as Category : "other",
      booking_reference: String(form.get("booking_reference") ?? "").trim() || null,
      message: String(form.get("message") ?? ""),
    },
  });
  if (error || !data) return { error: (error as ApiProblem)?.detail ?? "Your request could not be sent." };
  redirect(`/account/requests/${data.id}`);
}

export async function reply(_: RequestState, form: FormData): Promise<RequestState> {
  const api = await serverApi({ storefront: true });
  const { error } = await api.POST("/v1/support/tickets/{ticket_id}/messages", {
    params: { path: { ticket_id: String(form.get("ticket_id")) } },
    body: { body: String(form.get("body") ?? ""), internal: false },
  });
  refresh();
  return error ? { error: (error as ApiProblem)?.detail ?? "Your reply could not be sent." } : {};
}
