import type { Schemas } from "@flyzenia/web-core/server";
import { Field, inputClass } from "@/components/action-form";
import { formatOverrides } from "@/lib/terms";

export function termsText(t: Schemas["ResellerTermsOut"] | null | undefined): string {
  if (!t) return "no markup";
  const pct = Number(t.markup_percent);
  const fixed = Number(t.markup_fixed);
  const parts = [`${pct} %`];
  if (fixed > 0) parts.push(`${fixed.toFixed(2)} ${t.currency} ${t.per_passenger ? "per passenger" : "per booking"}`);
  const n = t.overrides?.length ?? 0;
  return parts.join(" + ") + (n ? ` · ${n} carrier/route rate${n > 1 ? "s" : ""}` : "");
}

/** Markup fields shared by the terms and referral forms. */
type TermsLike = Pick<Schemas["ResellerTermsOut"], "markup_percent" | "markup_fixed" | "per_passenger" | "note"> & { overrides?: Schemas["TermsOverride-Output"][] };

export function TermsFields({ t }: { t?: TermsLike | null }) {
  return (
    <>
      <Field label="Markup %"><input name="markup_percent" type="number" min="0" max="50" step="0.01" defaultValue={t ? Number(t.markup_percent) : 0} className={`${inputClass} w-24`} /></Field>
      <Field label="Fixed amount"><input name="markup_fixed" type="number" min="0" step="0.01" defaultValue={t ? Number(t.markup_fixed) : 0} className={`${inputClass} w-28`} /></Field>
      <Field label="Fixed amount is">
        <select name="per_passenger" defaultValue={t && !t.per_passenger ? "booking" : "passenger"} className={inputClass}>
          <option value="passenger">per passenger</option><option value="booking">per booking</option>
        </select>
      </Field>
      <Field label="Note"><input name="note" maxLength={500} defaultValue={t?.note ?? ""} className={`${inputClass} w-56`} /></Field>
      <Field label="Carrier / route rates (one per line, e.g. BA 5 · LHR-DXB 8 · EK *-DXB 7 +2)">
        <textarea name="overrides" rows={3} defaultValue={formatOverrides(t?.overrides)} placeholder="Most specific line wins; others use the base rate"
                  className={`${inputClass} w-96 font-mono`} />
      </Field>
    </>
  );
}

export function Refused({ error }: { error: unknown }) {
  const p = (error ?? {}) as { detail?: string };
  return <p className="text-sm text-red-600">{p.detail ?? "The reseller network is not available to you."}</p>;
}
