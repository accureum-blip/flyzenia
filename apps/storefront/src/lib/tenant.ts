import "server-only";
import { createApiClient, type Schemas } from "@flyzenia/api-client";
import { requestHost } from "@flyzenia/web-core/server";
import { cookies } from "next/headers";
import { connection } from "next/server";
import { cache } from "react";

export type Tenant = Schemas["PublicTenant"];
export type ThemeLayout = NonNullable<Tenant["theme"]>["layout"];

/** Set by /theme-preview: shows this browser the site in another of the brand's themes. */
export const THEME_PREVIEW_COOKIE = "fz-theme-preview";

/** Resolves the storefront brand (theme, currencies, products) from the request host, once per request (§4.5). */
export const currentTenant = cache(async (): Promise<Tenant | null> => {
  const host = await requestHost();
  await connection();   // per-request data: the API client's request ids must not be read while prerendering
  const api = createApiClient({ baseUrl: process.env.API_URL ?? "http://127.0.0.1:8000" });
  const preview = (await cookies()).get(THEME_PREVIEW_COOKIE)?.value;
  const query = preview && /^[a-z0-9-]{2,40}$/.test(preview) ? { host, preview_theme: preview } : { host };
  const { data } = await api.GET("/v1/tenants/resolve", { params: { query } });
  return data ?? null;
});

const FONTS: Record<string, string> = {
  sans: "var(--font-geist-sans), Arial, Helvetica, sans-serif",
  serif: "Georgia, 'Times New Roman', serif",
  rounded: "ui-rounded, 'SF Pro Rounded', 'Nunito', var(--font-geist-sans), sans-serif",
  geometric: "'Avenir Next', Avenir, 'Century Gothic', Futura, var(--font-geist-sans), sans-serif",
  condensed: "'Roboto Condensed', 'Arial Narrow', 'Helvetica Neue', var(--font-geist-sans), sans-serif",
};

/** Card and button corners (Tailwind's radius scale). Soft is Tailwind's own. */
const RADII: Record<string, string> = {
  sharp: "--radius-lg:.2rem;--radius-xl:.25rem;--radius-2xl:.3rem;--radius-3xl:.4rem;",
  soft: "",
  round: "--radius-lg:.75rem;--radius-xl:1.1rem;--radius-2xl:1.6rem;--radius-3xl:2.2rem;",
};
const SURFACES: Record<string, string> = { light: "#f6f8fb", warm: "#faf6ef", cool: "#eef4f8" };
const HEADERS: Record<string, string> = {
  light: "",
  brand: "--header-bg:var(--brand);--header-fg:#fff;--header-muted:rgb(255 255 255/.85);--header-border:transparent;--header-cta:var(--brand-accent);",
  dark: "--header-bg:#0f172a;--header-fg:#fff;--header-muted:rgb(255 255 255/.75);--header-border:transparent;",
};

const HEX = /^#[0-9a-f]{6}$/i;

/** CSS variables for the brand. Colours are validated hex values and the font comes from a fixed list. */
export function brandCss(t: Tenant | null): string {
  if (!t) return "";
  const b = t.branding;
  const brand = HEX.test(b.primary_color) ? b.primary_color : "#0369a1";
  const accent = HEX.test(b.accent_color) ? b.accent_color : "#f59e0b";
  const style = t.theme?.style;
  const font = FONTS[style?.font ?? b.font] ?? FONTS.sans;
  const theme = style
    ? `${RADII[style.radius] ?? ""}--background:${SURFACES[style.surface] ?? SURFACES.light};${HEADERS[style.header] ?? ""}`
      + (style.font === "condensed" ? "--brand-stretch:condensed;" : "")
    : "";
  return `:root{--brand:${brand};--brand-accent:${accent};--brand-font:${font};${theme}}`;
}
