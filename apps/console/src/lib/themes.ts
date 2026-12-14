import type { Schemas } from "@flyzenia/web-core/server";

export type ThemeStyle = Schemas["ThemeStyle"];
export type ThemeLayout = Schemas["ThemeOut"]["layout"];

export const LAYOUTS: Record<ThemeLayout, { label: string; about: string }> = {
  horizon: { label: "Horizon", about: "Full-width colour band; the search card overlaps it" },
  split: { label: "Split", about: "Message on the left, search on the right" },
  spotlight: { label: "Spotlight", about: "Search centred on a tall colour stage" },
  minimal: { label: "Minimal", about: "No banner: a clean heading over the search" },
  magazine: { label: "Magazine", about: "Banner plus destination tiles to inspire" },
};

export const FONTS: Record<ThemeStyle["font"], { label: string; css: string }> = {
  sans: { label: "Clean", css: "ui-sans-serif, system-ui, Arial, sans-serif" },
  serif: { label: "Classic serif", css: "Georgia, 'Times New Roman', serif" },
  rounded: { label: "Friendly rounded", css: "ui-rounded, 'SF Pro Rounded', 'Nunito', system-ui, sans-serif" },
  geometric: { label: "Geometric", css: "'Avenir Next', Avenir, 'Century Gothic', Futura, system-ui, sans-serif" },
  condensed: { label: "Condensed", css: "'Roboto Condensed', 'Arial Narrow', 'Helvetica Neue', system-ui, sans-serif" },
};
export const RADII: Record<ThemeStyle["radius"], string> = { sharp: "Square", soft: "Soft", round: "Round" };
export const SURFACES: Record<ThemeStyle["surface"], { label: string; bg: string }> = {
  light: { label: "White", bg: "#f8fafc" }, warm: { label: "Warm", bg: "#fbf7f0" }, cool: { label: "Cool", bg: "#eef4f8" },
};
export const HEADERS: Record<ThemeStyle["header"], string> = { light: "Light", brand: "Brand colour", dark: "Dark" };
