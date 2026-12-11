import { Field, inputClass } from "@/components/action-form";

/** Inputs read by ruleBody() in pricing/actions.ts. */
export function RuleFields({ currency }: { currency: string }) {
  return (
    <>
      <Field label="Name"><input name="name" required minLength={2} className={inputClass} /></Field>
      <Field label="Percent"><input name="percent" type="number" step="0.0001" min="0" max="100" placeholder="0" className={inputClass} /></Field>
      <Field label={`Fixed amount (${currency})`}><input name="fixed_amount" type="number" step="0.01" min="0" placeholder="0" className={inputClass} /></Field>
      <label className="flex items-center gap-2 self-end pb-2 text-sm"><input type="checkbox" name="per_passenger" /> per passenger</label>
      <Field label="Priority (lower wins)"><input name="priority" type="number" min="1" max="1000" defaultValue={100} className={inputClass} /></Field>
      <Field label="Only from (IATA)"><input name="cond_origin" maxLength={3} className={inputClass} /></Field>
      <Field label="Only to (IATA)"><input name="cond_destination" maxLength={3} className={inputClass} /></Field>
      <Field label="Only airline"><input name="cond_carrier" maxLength={2} className={inputClass} /></Field>
      <Field label="Only cabin">
        <select name="cond_cabin" className={inputClass} defaultValue="">
          <option value="">any</option><option value="economy">economy</option><option value="premium_economy">premium economy</option>
          <option value="business">business</option><option value="first">first</option>
        </select>
      </Field>
      <Field label="Only fare brand"><input name="cond_fare_brand" className={inputClass} /></Field>
      <Field label="Starts (default now)"><input name="effective_from" type="datetime-local" className={inputClass} /></Field>
      <Field label="Ends (optional)"><input name="effective_to" type="datetime-local" className={inputClass} /></Field>
    </>
  );
}
