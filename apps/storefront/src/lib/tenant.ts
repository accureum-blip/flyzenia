import "server-only";
import { createApiClient, type Schemas } from "@flyzenia/api-client";
import { requestHost } from "@flyzenia/web-core/server";
import { connection } from "next/server";
import { cache } from "react";

export type Tenant = Schemas["PublicTenant"];

/** Resolves the storefront brand (theme, currencies, products) from the request host, once per request (§4.5). */
export const currentTenant = cache(async (): Promise<Tenant | null> => {
  const host = await requestHost();
  await connection();   // per-request data: the API client's request ids must not be read while prerendering
  const api = createApiClient({ baseUrl: process.env.API_URL ?? "http://127.0.0.1:8000" });
  const { data } = await api.GET("/v1/tenants/resolve", { params: { query: { host } } });
  return data ?? null;
});

const FONTS: Record<string, string> = {
  sans: "var(--font-geist-sans), Arial, Helvetica, sans-serif",
  serif: "Georgia, 'Times New Roman', serif",
  rounded: "ui-rounded, 'SF Pro Rounded', 'Nunito', var(--font-geist-sans), sans-serif",
};

const HEX = /^#[0-9a-f]{6}$/i;

/** CSS variables for the brand. Colours are validated hex values and the font comes from a fixed list. */
export function brandCss(t: Tenant | null): string {
  if (!t) return "";
  const b = t.branding;
  const brand = HEX.test(b.primary_color) ? b.primary_color : "#0369a1";
  const accent = HEX.test(b.accent_color) ? b.accent_color : "#f59e0b";
  return `:root{--brand:${brand};--brand-accent:${accent};--brand-font:${FONTS[b.font] ?? FONTS.sans};}`;
}
