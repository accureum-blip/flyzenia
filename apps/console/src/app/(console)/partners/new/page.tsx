import { newActionKey } from "@flyzenia/web-core/server";
import { connection } from "next/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { AddressFields } from "@/components/partner-ui";
import { createPartner } from "../actions";

export default function NewPartnerPage() {
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <h1 className="text-2xl font-semibold">New partner</h1>
      <p className="text-sm text-slate-600">
        Creates the account. With “invite owner” ticked, review starts and the contact receives an invitation to
        complete onboarding (company profile and documents).
      </p>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
        <NewPartnerForm />
      </Suspense>
    </div>
  );
}

async function NewPartnerForm() {
  await connection(); // a fresh idempotency key per page view
  return (
    <ActionForm action={createPartner} className="grid grid-cols-2 gap-3">
      <input type="hidden" name="action_key" value={newActionKey()} />
      <Field label="Type">
        <select name="partner_type" className={inputClass}>
          <option value="agency">Travel agency</option><option value="corporate">Corporate client</option>
          <option value="wholesaler">Wholesaler / reseller</option>
        </select>
      </Field>
      <Field label="Legal name"><input name="legal_name" required minLength={2} className={inputClass} /></Field>
      <Field label="Trading name"><input name="trading_name" className={inputClass} /></Field>
      <Field label="Country (ISO)"><input name="country" required maxLength={2} placeholder="GB" className={inputClass} /></Field>
      <Field label="Currency"><input name="currency" required maxLength={3} placeholder="GBP" className={inputClass} /></Field>
      <Field label="Contact name"><input name="contact_name" required minLength={2} className={inputClass} /></Field>
      <Field label="Contact email"><input name="contact_email" type="email" required className={inputClass} /></Field>
      <Field label="Contact phone"><input name="contact_phone" className={inputClass} /></Field>
      <Field label="Website"><input name="website" className={inputClass} /></Field>
      <Field label="Company registration no."><input name="registration_number" className={inputClass} /></Field>
      <Field label="IATA number"><input name="iata_number" className={inputClass} /></Field>
      <AddressFields />
      <Field label="Internal notes"><textarea name="message" rows={2} className={inputClass} /></Field>
      <label className="col-span-2 flex items-center gap-2 text-sm">
        <input type="checkbox" name="invite_owner" defaultChecked /> Invite the contact as account owner now
      </label>
      <div className="col-span-2"><Submit>Create partner</Submit></div>
    </ActionForm>
  );
}
