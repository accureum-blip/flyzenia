"use server";

import type { Schemas } from "@flyzenia/web-core/server";
import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { address, type FormState, invitationBody, problem, required, text } from "@/lib/forms";
import { parseOverrides } from "@/lib/terms";

const pid = (form: FormData) => String(form.get("partner_id"));

export async function createPartner(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/partners", {
    params: { header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: {
      partner_type: String(form.get("partner_type")) as Schemas["PartnerCreate"]["partner_type"],
      legal_name: required(form, "legal_name") ?? "",
      trading_name: text(form, "trading_name") ?? null,
      country: (required(form, "country") ?? "").toUpperCase(),
      currency: (required(form, "currency") ?? "").toUpperCase(),
      contact_name: required(form, "contact_name") ?? "",
      contact_email: required(form, "contact_email") ?? "",
      contact_phone: text(form, "contact_phone") ?? null,
      website: text(form, "website") ?? null,
      registration_number: text(form, "registration_number") ?? null,
      iata_number: text(form, "iata_number") ?? null,
      address: address(form),
      message: text(form, "message") ?? null,
      invite_owner: form.get("invite_owner") === "on",
    },
  });
  if (error || !data) return problem(error);
  redirect(`/partners/${data.id}`);
}

export async function transition(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/partners/{partner_id}/transitions", {
    params: { path: { partner_id: pid(form) } },
    body: { action: String(form.get("action")) as Schemas["TransitionRequest"]["action"], reason: text(form, "reason") ?? null },
  });
  refresh();
  return error ? problem(error) : { ok: "Done" };
}

export async function updatePartner(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const body: Schemas["PartnerUpdate"] = {
    legal_name: required(form, "legal_name"),
    trading_name: text(form, "trading_name"),
    contact_name: required(form, "contact_name"),
    contact_email: required(form, "contact_email"),
    contact_phone: text(form, "contact_phone"),
    website: text(form, "website"),
    tax_id: text(form, "tax_id"),
    registration_number: text(form, "registration_number"),
    iata_number: text(form, "iata_number"),
    agreement_reference: text(form, "agreement_reference"),
    agreement_signed_at: text(form, "agreement_signed_at"),
    risk_rating: (text(form, "risk_rating") ?? null) as Schemas["PartnerUpdate"]["risk_rating"],
    notes: text(form, "notes"),
    address: address(form),
  };
  const { error } = await api.PATCH("/v1/admin/partners/{partner_id}", { params: { path: { partner_id: pid(form) } }, body });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

export async function updateSettings(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const amount = text(form, "max_booking_amount");
  const daily = text(form, "daily_booking_limit");
  const { error } = await api.PUT("/v1/admin/partners/{partner_id}/settings", {
    params: { path: { partner_id: pid(form) } },
    body: {
      branches_enabled: form.get("branches_enabled") === "on",
      teams_enabled: form.get("teams_enabled") === "on",
      hierarchy_enabled: form.get("hierarchy_enabled") === "on",
      require_mfa: form.get("require_mfa") === "on",
      allowed_products: ["flight"],
      payment_methods: form.getAll("payment_methods").map(String) as Schemas["PartnerSettingsUpdate"]["payment_methods"],
      max_booking_amount: amount ?? null,
      daily_booking_limit: daily ? Number(daily) : null,
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Settings saved" };
}

export async function reviewDocument(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/partners/{partner_id}/documents/{document_id}/review", {
    params: { path: { partner_id: pid(form), document_id: String(form.get("document_id")) } },
    body: { status: String(form.get("status")) as "approved" | "rejected", note: text(form, "note") ?? null },
  });
  refresh();
  return error ? problem(error) : {};
}

export async function staffInvite(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/partners/{partner_id}/invitations", {
    params: { path: { partner_id: pid(form) }, header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: invitationBody(form),
  });
  refresh();
  return error ? problem(error) : { ok: "Invitation sent" };
}

export async function staffInvitationAction(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const params = { path: { partner_id: pid(form), invitation_id: String(form.get("invitation_id")) } };
  const { error } = form.get("op") === "revoke"
    ? await api.POST("/v1/admin/partners/{partner_id}/invitations/{invitation_id}/revoke", { params })
    : await api.POST("/v1/admin/partners/{partner_id}/invitations/{invitation_id}/resend", { params });
  refresh();
  return error ? problem(error) : { ok: form.get("op") === "revoke" ? "Revoked" : "Sent again" };
}

export async function staffMemberStatus(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/partners/{partner_id}/members/{user_id}/{action}", {
    params: { path: { partner_id: pid(form), user_id: String(form.get("user_id")),
                      action: String(form.get("op")) as "deactivate" | "reactivate" } },
  });
  refresh();
  return error ? problem(error) : {};
}

export async function addRelationship(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/partners/{partner_id}/relationships", {
    params: { path: { partner_id: pid(form) } },
    body: {
      child_partner_id: String(form.get("child_partner_id")),
      relationship_type: String(form.get("relationship_type")) as Schemas["RelationshipCreate"]["relationship_type"],
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Linked" };
}

export async function removeRelationship(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.DELETE("/v1/admin/partners/{partner_id}/relationships/{relationship_id}", {
    params: { path: { partner_id: pid(form), relationship_id: String(form.get("relationship_id")) } },
  });
  refresh();
  return error ? problem(error) : {};
}

/** Staff set reseller terms on the parent partner's behalf (audited; closes the current terms). */
export async function staffSetTerms(_: FormState, form: FormData): Promise<FormState> {
  const { overrides, error: bad } = parseOverrides(String(form.get("overrides") ?? ""));
  if (bad) return { error: bad };
  const api = await serverApi();
  const { error } = await api.PUT("/v1/admin/partners/{partner_id}/relationships/{relationship_id}/terms", {
    params: { path: { partner_id: pid(form), relationship_id: String(form.get("relationship_id")) } },
    body: {
      markup_percent: text(form, "markup_percent") ?? "0",
      markup_fixed: text(form, "markup_fixed") ?? "0",
      per_passenger: form.get("per_passenger") !== "booking",
      note: text(form, "note") ?? null,
      overrides,
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Terms saved; they apply to new searches." };
}
