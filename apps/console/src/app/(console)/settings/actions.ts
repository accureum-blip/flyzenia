"use server";

import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { type FormState, problem } from "@/lib/forms";

const list = (v: FormDataEntryValue | null) =>
  String(v ?? "").split(/[\s,]+/).map((c) => c.trim().toUpperCase()).filter(Boolean);

export async function savePlatformSettings(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PUT("/v1/admin/settings/platform", {
    body: {
      name: String(form.get("name") ?? "").trim(),
      default_locale: String(form.get("default_locale") ?? "").trim(),
      default_currency: String(form.get("default_currency") ?? "").trim().toUpperCase(),
      currencies: list(form.get("currencies")),
      products: form.getAll("products").map(String) as ("flights" | "hotels")[],
      customer_signup: form.get("customer_signup") === "on",
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Settings saved" };
}

export async function setFxRate(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const base = String(form.get("base") ?? "").trim().toUpperCase();
  const quote = String(form.get("quote") ?? "").trim().toUpperCase();
  const { error } = await api.PUT("/v1/admin/settings/fx-rates", {
    body: { base, quote, rate: String(form.get("rate") ?? "").trim(), set_inverse: form.get("set_inverse") === "on" },
  });
  refresh();
  return error ? problem(error) : { ok: `${base} → ${quote} updated` };
}

/** Pull the ECB reference rates now (the worker also does this every working day). */
export async function refreshFxRates(): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/settings/fx-rates/refresh");
  refresh();
  if (error || !data) return problem(error);
  const parts = [
    data.updated.length ? `${data.updated.length} rate${data.updated.length === 1 ? "" : "s"} updated` : "No rates changed",
    `ECB rates of ${data.as_of}`,
  ];
  if (data.held_back.length) {
    parts.push(
      `held back (moved more than allowed, check and set by hand): ${data.held_back
        .map((h) => `${h.pair} ${h.change_pct > 0 ? "+" : ""}${h.change_pct}%`)
        .join(", ")}`,
    );
  }
  if (data.unsupported.length) parts.push(`not quoted by the ECB: ${data.unsupported.join(", ")}`);
  return data.held_back.length ? { error: parts.join(" · ") } : { ok: parts.join(" · ") };
}
