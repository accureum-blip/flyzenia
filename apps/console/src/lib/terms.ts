import type { Schemas } from "@flyzenia/web-core/server";

type Override = Schemas["TermsOverride-Input"];

/** One override per line: `[carrier] [ORIGIN-DEST] percent [+fixed]`, e.g. `BA 5`, `LHR-DXB 8`,
 *  `*-JFK 6 +2`, `EK LHR-DXB 7.5`. `*` stands for any airport. */
export function parseOverrides(text: string): { overrides: Override[]; error?: string } {
  const overrides: Override[] = [];
  for (const [i, raw] of text.split("\n").entries()) {
    const line = raw.trim().toUpperCase();
    if (!line) continue;
    const m = line.match(/^(?:([A-Z0-9]{2})\s+)?(?:([A-Z]{3}|\*)-([A-Z]{3}|\*)\s+)?(\d+(?:\.\d+)?)\s*%?(?:\s*\+\s*(\d+(?:\.\d+)?))?$/);
    if (!m || (!m[1] && !m[2])) return { overrides, error: `Line ${i + 1}: write e.g. "BA 5", "LHR-DXB 8" or "EK LHR-DXB 7 +2"` };
    const airport = (a?: string) => (a && a !== "*" ? a : null);
    overrides.push({ carrier: m[1] ?? null, origin: airport(m[2]), destination: airport(m[3]), markup_percent: m[4], markup_fixed: m[5] ?? "0" });
  }
  return { overrides };
}

export function formatOverrides(list: Override[] | null | undefined): string {
  return (list ?? []).map((o) => {
    const route = o.origin || o.destination ? `${o.origin ?? "*"}-${o.destination ?? "*"}` : "";
    const fixed = Number(o.markup_fixed ?? 0) > 0 ? ` +${Number(o.markup_fixed)}` : "";
    return [o.carrier, route, `${Number(o.markup_percent ?? 0)}${fixed}`].filter(Boolean).join(" ");
  }).join("\n");
}
