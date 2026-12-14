import type { ReactNode } from "react";
import { FONTS, SURFACES, type ThemeLayout, type ThemeStyle } from "@/lib/themes";

const R = { sharp: 0, soft: 4, round: 9 } as const;

/** A small sketch of a website theme: header, homepage layout, fonts, corners and colours. `colours` shows it with
 *  the agency's own colours (they keep them when they switch theme). */
export function ThemePreview({ layout, style, colours, name }: {
  layout: ThemeLayout; style: ThemeStyle; colours?: { primary: string; accent: string }; name?: string;
}) {
  const primary = colours?.primary ?? style.primary;
  const accent = colours?.accent ?? style.accent;
  const r = R[style.radius];
  const header = style.header === "brand" ? { bg: primary, fg: "#fff" } : style.header === "dark" ? { bg: "#0f172a", fg: "#fff" }
    : { bg: "#ffffff", fg: "#0f172a" };
  const line = (w: string, c = "rgba(255,255,255,.85)", h = 5) => <div style={{ width: w, height: h, background: c, borderRadius: 3 }} />;
  const card = (wide = "86%") => (
    <div style={{ width: wide, background: "#fff", borderRadius: r, boxShadow: "0 2px 6px rgba(15,23,42,.15)", padding: 6, display: "flex", gap: 4, alignItems: "center" }}>
      <div style={{ flex: 1, height: 9, borderRadius: Math.min(r, 4), border: "1px solid #e2e8f0" }} />
      <div style={{ flex: 1, height: 9, borderRadius: Math.min(r, 4), border: "1px solid #e2e8f0" }} />
      <div style={{ width: 22, height: 9, borderRadius: Math.min(r, 4), background: accent }} />
    </div>
  );
  const band = `linear-gradient(135deg, ${primary}, ${primary}cc)`;
  const heading = (c: string) => (
    <div style={{ fontFamily: FONTS[style.font].css, fontWeight: 700, fontSize: 11, color: c, lineHeight: 1.1,
      fontStretch: style.font === "condensed" ? "condensed" : undefined }}>Where to next?</div>
  );
  const bodies: Record<ThemeLayout, ReactNode> = {
    horizon: (
      <>
        <div style={{ background: band, padding: "10px 10px 18px", display: "flex", flexDirection: "column", gap: 4 }}>{heading("#fff")}{line("55%")}</div>
        <div style={{ display: "flex", justifyContent: "center", marginTop: -10 }}>{card()}</div>
      </>
    ),
    split: (
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6, padding: 10, alignItems: "center" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>{heading(primary)}{line("80%", "#94a3b8")}{line("60%", "#cbd5e1")}</div>
        <div style={{ background: band, borderRadius: r, padding: 8, display: "flex", justifyContent: "center" }}>{card("100%")}</div>
      </div>
    ),
    spotlight: (
      <div style={{ background: `radial-gradient(circle at 50% 30%, ${primary}cc, ${primary} 60%, #0f172a)`, padding: "14px 10px 16px",
        display: "flex", flexDirection: "column", alignItems: "center", gap: 6 }}>
        {heading("#fff")}{line("40%")}{card("80%")}
      </div>
    ),
    minimal: (
      <div style={{ padding: "12px 12px 6px", display: "flex", flexDirection: "column", gap: 5 }}>
        {heading(primary)}{line("50%", "#94a3b8")}
        <div style={{ borderTop: `2px solid ${primary}`, paddingTop: 6 }}>{card("100%")}</div>
      </div>
    ),
    magazine: (
      <>
        <div style={{ background: band, padding: "8px 10px 14px", display: "flex", flexDirection: "column", gap: 3 }}>{heading("#fff")}</div>
        <div style={{ display: "flex", justifyContent: "center", marginTop: -8 }}>{card()}</div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 4, padding: "6px 10px 0" }}>
          {[primary, accent, `${primary}99`].map((c, i) => <div key={i} style={{ height: 16, borderRadius: r, background: c }} />)}
        </div>
      </>
    ),
  };
  return (
    <div role="img" aria-label={name ? `${name} preview` : "Theme preview"}
      style={{ background: SURFACES[style.surface].bg, borderRadius: 8, overflow: "hidden", height: 120, border: "1px solid #e2e8f0" }}>
      <div style={{ background: header.bg, color: header.fg, display: "flex", alignItems: "center", gap: 4, padding: "4px 8px",
        borderBottom: style.header === "light" ? "1px solid #e2e8f0" : undefined }}>
        <div style={{ width: 8, height: 8, borderRadius: style.radius === "sharp" ? 0 : 4, background: style.header === "light" ? primary : accent }} />
        <div style={{ width: 28, height: 4, borderRadius: 2, background: header.fg, opacity: 0.8 }} />
        <div style={{ flex: 1 }} />
        {[14, 14, 14].map((w, i) => <div key={i} style={{ width: w, height: 3, borderRadius: 2, background: header.fg, opacity: 0.5 }} />)}
      </div>
      {bodies[layout]}
    </div>
  );
}

/** One line describing a style: font, corners, background and header. */
export function StyleSummary({ style }: { style: ThemeStyle }) {
  return (
    <span className="text-xs text-slate-500">
      {FONTS[style.font].label} · {style.radius} corners · {SURFACES[style.surface].label.toLowerCase()} page · {style.header} header
    </span>
  );
}
