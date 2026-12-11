import type { Metadata } from "next";
import Link from "next/link";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { apply } from "./actions";

export const metadata: Metadata = { title: "Become a partner · Flyzenia" };

/** Public application form for agencies, corporates and wholesalers (blueprint §8.1 step 1). */
export default function ApplyPage() {
  return (
    <main className="flex flex-1 justify-center bg-[radial-gradient(80%_50%_at_50%_0%,#e0e7ff_0%,transparent_70%)] p-6 sm:p-10">
     <div className="card animate-fade-up flex w-full max-w-2xl flex-col gap-6 self-start p-8">
      <div>
        <span className="chip mb-3 bg-indigo-50 text-indigo-700 ring-1 ring-indigo-200">Partner programme</span>
        <h1 className="text-3xl font-semibold">Partner with Flyzenia</h1>
        <p className="mt-1 text-sm text-slate-600">
          Travel agencies, corporate travel buyers and wholesalers can apply for a B2B account. We review every
          application and reply by email. Already a partner? <Link href="/login" className="font-medium text-indigo-600 hover:underline">Sign in</Link>.
        </p>
      </div>
      <ActionForm action={apply} className="grid grid-cols-2 gap-3">
        <Field label="You are a">
          <select name="partner_type" className={inputClass}>
            <option value="agency">Travel agency</option><option value="corporate">Company booking business travel</option>
            <option value="wholesaler">Wholesaler / reseller</option>
          </select>
        </Field>
        <Field label="Registered company name"><input name="legal_name" required minLength={2} className={inputClass} /></Field>
        <Field label="Trading name"><input name="trading_name" className={inputClass} /></Field>
        <Field label="Country (ISO code)"><input name="country" required maxLength={2} placeholder="GB" className={inputClass} /></Field>
        <Field label="Billing currency"><input name="currency" required maxLength={3} placeholder="GBP" className={inputClass} /></Field>
        <Field label="Company registration no."><input name="registration_number" className={inputClass} /></Field>
        <Field label="IATA number (agencies)"><input name="iata_number" className={inputClass} /></Field>
        <Field label="Website"><input name="website" className={inputClass} /></Field>
        <Field label="Your name"><input name="contact_name" required minLength={2} className={inputClass} /></Field>
        <Field label="Work email"><input name="contact_email" type="email" required className={inputClass} /></Field>
        <Field label="Phone"><input name="contact_phone" className={inputClass} /></Field>
        <Field label="City"><input name="address_city" className={inputClass} /></Field>
        <div className="col-span-2">
          <Field label="Tell us about your business (volumes, markets)"><textarea name="message" rows={3} maxLength={2000} className={inputClass} /></Field>
        </div>
        <div className="col-span-2"><Submit>Submit application</Submit></div>
      </ActionForm>
     </div>
    </main>
  );
}
