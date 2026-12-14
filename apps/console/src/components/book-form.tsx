"use client";

import type { Schemas } from "@flyzenia/api-client";
import { useActionState, useState } from "react";
import { book, bookForAgency, bookStayForAgency } from "@/app/(console)/desk/actions";
import type { FormState } from "@/lib/forms";
import { inputClass } from "./action-form";

interface Props {
  /** Exactly one of offerId / quoteId. */
  offerId?: string;
  quoteId?: string;
  customerId: string;
  customerEmail: string | null;
  total: string;
  currency: string;
  passengers: Record<string, number>;
  travellers: Traveller[];
  actionKey: string;
  /** White-label agency desk: book in this brand, then send the customer a payment link. */
  agencyTenantId?: string;
  /** Agency desk for a hotel, car or cruise (guests instead of passengers). */
  product?: "hotel" | "car" | "cruise";
}

type Traveller = Pick<Schemas["TravellerOut"], "id" | "given_name" | "family_name" | "date_of_birth" | "document_number_masked">;

function Passenger({ i, type, travellers, noun = "Passenger" }: { i: number; type: string; travellers: Traveller[]; noun?: string }) {
  const [saved, setSaved] = useState("");
  return (
    <fieldset className="grid grid-cols-4 gap-2 rounded-lg border p-3 text-sm">
      <legend className="px-1 font-medium capitalize">{noun} {i + 1} · {type}</legend>
      <input type="hidden" name={`p${i}_passenger_type`} value={type} />
      {travellers.length > 0 && (
        <select name={`p${i}_traveller_id`} value={saved} onChange={(e) => setSaved(e.target.value)} className={`${inputClass} col-span-4`} aria-label="Saved traveller">
          <option value="">Enter details below</option>
          {travellers.map((t) => (
            <option key={t.id} value={t.id}>{t.given_name} {t.family_name}{t.date_of_birth ? ` · ${t.date_of_birth}` : ""}{t.document_number_masked ? ` · passport ${t.document_number_masked}` : ""}</option>
          ))}
        </select>
      )}
      {!saved && (
        <>
          <select name={`p${i}_title`} defaultValue="" className={inputClass} aria-label="Title">
            <option value="">Title</option><option value="mr">Mr</option><option value="ms">Ms</option>
            <option value="mrs">Mrs</option><option value="mx">Mx</option><option value="dr">Dr</option>
          </select>
          <input name={`p${i}_given_name`} required placeholder="Given names" aria-label="Given names" className={inputClass} />
          <input name={`p${i}_family_name`} required placeholder="Family name" aria-label="Family name" className={inputClass} />
          <select name={`p${i}_gender`} defaultValue="unspecified" className={inputClass} aria-label="Gender">
            <option value="unspecified">Gender</option><option value="female">Female</option><option value="male">Male</option>
          </select>
          <label className="text-xs text-slate-500">Date of birth<input name={`p${i}_date_of_birth`} type="date" required={type !== "adult"} className={`${inputClass} w-full`} /></label>
          <label className="text-xs text-slate-500">Passport no.<input name={`p${i}_document_number`} className={`${inputClass} w-full`} /></label>
          <label className="text-xs text-slate-500">Passport expiry<input name={`p${i}_document_expiry`} type="date" className={`${inputClass} w-full`} /></label>
          <label className="text-xs text-slate-500">Nationality<input name={`p${i}_nationality`} maxLength={2} placeholder="GB" className={`${inputClass} w-full uppercase`} /></label>
        </>
      )}
    </fieldset>
  );
}

/** Passengers and contact for an offer or a quote. Price changes come back for the agent to accept. */
export function BookForm({ offerId, quoteId, customerId, customerEmail, total, currency, passengers, travellers, actionKey, agencyTenantId, product }: Props) {
  const [state, action, pending] = useActionState<FormState, FormData>(product ? bookStayForAgency : agencyTenantId ? bookForAgency : book, {});
  const noun = product ? "Guest" : "Passenger";
  const slots = (["adult", "child", "infant"] as const).flatMap((t) => Array(passengers[t] ?? 0).fill(t) as string[]);
  const expected = state.newTotal ?? total;
  const fmt = (v: string) => new Intl.NumberFormat("en", { style: "currency", currency }).format(Number(v));
  return (
    <form action={action} className="flex max-w-4xl flex-col gap-4">
      {offerId && <input type="hidden" name="offer_id" value={offerId} />}
      {quoteId && <input type="hidden" name="quote_id" value={quoteId} />}
      <input type="hidden" name="customer_id" value={customerId} />
      {agencyTenantId && <input type="hidden" name="tenant_id" value={agencyTenantId} />}
      {product && <input type="hidden" name="product" value={product} />}
      <input type="hidden" name="action_key" value={actionKey} />
      <input type="hidden" name="expected_total" value={expected} />
      <input type="hidden" name="passenger_count" value={slots.length} />
      {slots.map((type, i) => <Passenger key={i} i={i} type={type} travellers={travellers} noun={noun} />)}
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" name="save_travellers" defaultChecked /> Save new {noun.toLowerCase()}s to the customer&apos;s profile</label>
      {!agencyTenantId && <label className="flex items-center gap-2 text-sm">
        <span className="text-slate-600">Your reference (optional)</span>
        <input name="downstream_reference" maxLength={60} aria-label="Your reference" className={`${inputClass} w-48`} />
        <span className="text-xs text-slate-500">your own file number; partners you sell through see it</span>
      </label>}
      <fieldset className="grid grid-cols-2 gap-2 rounded-lg border p-3 text-sm">
        <legend className="px-1 font-medium">Booking contact</legend>
        <input name="contact_email" type="email" placeholder={customerEmail ?? "Email (required: customer has none)"} required={!customerEmail} aria-label="Contact email" className={inputClass} />
        <input name="contact_phone" type="tel" placeholder="Phone (optional)" aria-label="Contact phone" className={inputClass} />
        <p className="col-span-2 text-xs text-slate-500">Leave empty to use the customer&apos;s email and phone. {product ? "Supplier" : "Airline"} messages go here.</p>
      </fieldset>
      {state.error && <p role="alert" className="text-sm text-red-600">{state.error}</p>}
      <button disabled={pending} className="self-start rounded-lg bg-slate-900 px-5 py-2 text-white disabled:opacity-50">
        {pending ? "Booking…" : state.newTotal ? `Accept ${fmt(expected)} and create booking` : `Create booking · ${fmt(expected)}`}
      </button>
      <p className="text-xs text-slate-500">
        The booking is held for payment for up to 30 minutes{agencyTenantId ? "; next, send the customer a link to pay by card on your site" : ""}.
      </p>
    </form>
  );
}
