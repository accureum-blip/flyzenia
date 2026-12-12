"use server";

import type { Schemas } from "@flyzenia/web-core/server";
import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { type FormState, problem, text } from "@/lib/forms";

type Status = "open" | "in_progress" | "waiting_on_requester" | "resolved" | "closed";
type Priority = "low" | "normal" | "high" | "urgent";
type Category = "booking_change" | "cancellation_refund" | "payment" | "schedule_change" | "ticketing" | "account" | "technical" | "other";

function amendmentFrom(form: FormData): Schemas["AmendmentIn"] | null {
  const kind = text(form, "amendment_kind");
  const num = (k: string) => (text(form, k) ? Number(text(form, k)) : null);
  if (kind === "name_correction")
    return { kind, passenger_sequence: num("passenger_sequence"), given_name: text(form, "given_name") ?? null,
             family_name: text(form, "family_name") ?? null, flexible_days: 0 };
  if (kind === "date_change")
    return { kind, journey: num("journey"), new_date: text(form, "new_date") ?? null,
             flexible_days: num("flexible_days") ?? 0 };
  return null;
}

export async function createTicket(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/support/tickets", {
    body: {
      subject: String(form.get("subject") ?? "").trim(),
      category: String(form.get("category") ?? "other") as Category,
      priority: String(form.get("priority") ?? "normal") as Priority,
      booking_reference: text(form, "booking_reference") ?? null,
      message: String(form.get("message") ?? "").trim(),
      amendment: amendmentFrom(form),
      requester_name: text(form, "requester_name") ?? null,
      requester_email: text(form, "requester_email") ?? null,
    },
  });
  if (error || !data) return problem(error);
  redirect(`/support/${data.id}`);
}

export async function replyTicket(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const internal = form.get("internal") === "on";
  const status = text(form, "status");
  const { error } = await api.POST("/v1/support/tickets/{ticket_id}/messages", {
    params: { path: { ticket_id: String(form.get("ticket_id")) } },
    body: { body: String(form.get("body") ?? "").trim(), internal, status: (status ?? null) as Status | null },
  });
  refresh();
  return error ? problem(error) : { ok: internal ? "Internal note added" : "Reply sent" };
}

export async function updateTicket(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const assignee = text(form, "assigned_to_user_id");
  const body: Record<string, unknown> = {};
  for (const key of ["status", "priority", "category"]) {
    const v = text(form, key);
    if (v) body[key] = v;
  }
  if (form.has("assigned_to_user_id")) {
    if (assignee) body.assigned_to_user_id = assignee;
    else body.unassign = true;
  }
  const { error } = await api.PATCH("/v1/support/tickets/{ticket_id}", {
    params: { path: { ticket_id: String(form.get("ticket_id")) } },
    body: body as never,
  });
  refresh();
  return error ? problem(error) : { ok: "Ticket updated" };
}
