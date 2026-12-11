import type { Schemas } from "@flyzenia/web-core/server";
import { Field, inputClass } from "@/components/action-form";

export function termsText(t: Schemas["ResellerTermsOut"] | null | undefined): string {
  if (!t) return "no markup";
  const pct = Number(t.markup_percent);
  const fixed = Number(t.markup_fixed);
  const parts = [`${pct} %`];
  if (fixed > 0) parts.push(`${fixed.toFixed(2)} ${t.currency} ${t.per_passenger ? "per passenger" : "per booking"}`);
  return parts.join(" + ");
}

/** Markup fields shared by the terms and referral forms. */
export function TermsFields({ t }: { t?: Schemas["ResellerTermsOut"] | null }) {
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
    </>
  );
}

export function Refused({ error }: { error: unknown }) {
  const p = (error ?? {}) as { detail?: string };
  return <p className="text-sm text-red-600">{p.detail ?? "The reseller network is not available to you."}</p>;
}
