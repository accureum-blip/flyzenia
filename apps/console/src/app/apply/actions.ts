"use server";

import type { Schemas } from "@flyzenia/web-core/server";
import { serverApi } from "@flyzenia/web-core/server";
import { address, type FormState, problem, required, text } from "@/lib/forms";

export async function apply(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner-applications", {
    body: {
      partner_type: String(form.get("partner_type")) as Schemas["PartnerApplication"]["partner_type"],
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
    },
  });
  return error ? problem(error) : { ok: "Thank you. We have received your application and will be in touch by email." };
}
