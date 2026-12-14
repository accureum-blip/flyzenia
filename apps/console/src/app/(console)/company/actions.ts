"use server";

import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { address, type FormState, invitationBody, problem, required, text } from "@/lib/forms";

export async function updateProfile(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/partner/profile", {
    body: {
      trading_name: text(form, "trading_name"),
      contact_name: required(form, "contact_name"),
      contact_email: required(form, "contact_email"),
      contact_phone: text(form, "contact_phone"),
      website: text(form, "website"),
      tax_id: text(form, "tax_id"),
      registration_number: text(form, "registration_number"),
      iata_number: text(form, "iata_number"),
      address: address(form),
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

export async function uploadDocument(_: FormState, form: FormData): Promise<FormState> {
  const file = form.get("file");
  if (!(file instanceof File) || file.size === 0) return { error: "Choose a file to upload" };
  const upload = new FormData();
  upload.set("doc_type", String(form.get("doc_type")));
  upload.set("file", file, file.name);
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/documents", {
    body: upload as never,
    bodySerializer: (body) => body as unknown as FormData,
  });
  refresh();
  return error ? problem(error) : { ok: `Uploaded ${file.name}` };
}

export async function invite(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/invitations", {
    params: { header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: invitationBody(form),
  });
  refresh();
  return error ? problem(error) : { ok: "Invitation sent" };
}

export async function invitationAction(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const params = { path: { invitation_id: String(form.get("invitation_id")) } };
  const { error } = form.get("op") === "revoke"
    ? await api.POST("/v1/partner/invitations/{invitation_id}/revoke", { params })
    : await api.POST("/v1/partner/invitations/{invitation_id}/resend", { params });
  refresh();
  return error ? problem(error) : {};
}

export async function memberStatus(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/users/{user_id}/{action}", {
    params: { path: { user_id: String(form.get("user_id")), action: String(form.get("op")) as "deactivate" | "reactivate" } },
  });
  refresh();
  return error ? problem(error) : {};
}

export async function createBranch(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/branches", {
    body: { name: required(form, "name") ?? "", code: text(form, "code") ?? null, address: address(form) },
  });
  refresh();
  return error ? problem(error) : { ok: "Branch created" };
}

export async function setBranchStatus(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/partner/branches/{branch_id}", {
    params: { path: { branch_id: String(form.get("branch_id")) } },
    body: { status: String(form.get("status")) as "active" | "closed" },
  });
  refresh();
  return error ? problem(error) : {};
}

export async function createTeam(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/branches/{branch_id}/teams", {
    params: { path: { branch_id: String(form.get("branch_id")) } },
    body: { name: required(form, "name") ?? "" },
  });
  refresh();
  return error ? problem(error) : {};
}

export async function setTeamStatus(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/partner/teams/{team_id}", {
    params: { path: { team_id: String(form.get("team_id")) } },
    body: { status: String(form.get("status")) as "active" | "closed" },
  });
  refresh();
  return error ? problem(error) : {};
}

export async function grantColleagueRole(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const [role_code, scope_type] = String(form.get("role")).split(":") as [string, "partner" | "branch" | "team"];
  const scope_id = scope_type === "branch" ? text(form, "branch_id") : scope_type === "team" ? text(form, "team_id") : null;
  const { error } = await api.POST("/v1/partner/users/{user_id}/roles", {
    params: { path: { user_id: String(form.get("user_id")) } },
    body: { role_code, scope_type, scope_id: scope_id ?? null },
  });
  refresh();
  return error ? problem(error) : { ok: "Role added" };
}

export async function revokeColleagueRole(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.DELETE("/v1/partner/users/{user_id}/roles/{assignment_id}", {
    params: { path: { user_id: String(form.get("user_id")), assignment_id: String(form.get("assignment_id")) } },
  });
  refresh();
  return error ? problem(error) : { ok: "Role removed" };
}

export async function saveBranding(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PUT("/v1/partner/branding", {
    body: {
      display_name: required(form, "display_name") ?? "",
      primary_color: String(form.get("primary_color") ?? "#0f172a"),
      support_email: text(form, "support_email") ?? null,
      support_phone: text(form, "support_phone") ?? null,
      footer_text: text(form, "footer_text") ?? null,
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Brand saved; new documents and emails use it" };
}

export async function uploadBrandLogo(_: FormState, form: FormData): Promise<FormState> {
  const file = form.get("file");
  if (!(file instanceof File) || file.size === 0) return { error: "Choose an image" };
  const upload = new FormData();
  upload.set("file", file, file.name);
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/branding/logo", {
    body: upload as never,
    bodySerializer: (body) => body as unknown as FormData,
  });
  refresh();
  return error ? problem(error) : { ok: "Logo updated" };
}

export async function removeBrandLogo(): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.DELETE("/v1/partner/branding/logo");
  refresh();
  return error ? problem(error) : { ok: "Logo removed" };
}
