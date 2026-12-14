import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { InfoPage, Section } from "@/components/info-page";
import { currentTenant } from "@/lib/tenant";

export default function TermsPage() {
  return <Suspense fallback={<p className="text-slate-500">Loading…</p>}><Terms /></Suspense>;
}

const TOC: [string, string][] = [
  ["about", "About these terms"], ["booking", "Making a booking"], ["prices", "Prices and payment"],
  ["documents", "Travel documents"], ["changes", "Changes and cancellations"], ["suppliers", "Airlines and suppliers"],
  ["liability", "Our responsibility"], ["complaints", "Complaints"], ["law", "Governing law"],
];

/** Standard booking terms in the brand's name. A brand that sets its own terms URL sends visitors there instead. */
async function Terms() {
  const t = await currentTenant();
  if (!t) return null;
  const b = t.branding;
  if (b.terms_url) redirect(b.terms_url);
  const name = b.display_name;
  const contact = b.support_email ?? "our support team";
  return (
    <InfoPage eyebrow="Legal" title="Terms & conditions" toc={TOC}
              intro={<>These terms apply to every booking you make with {name}. Please read them before you book.</>}>
      <Section id="about" title="1. About these terms">
        <p>{name} (&ldquo;we&rdquo;, &ldquo;us&rdquo;) arranges travel services such as flights, hotels, car rental and cruises on your behalf. The contract for each service is between you and the airline or supplier that provides it; we act as their booking agent.</p>
        <p>By completing a booking you confirm that you are at least 18 years old, that the details you give are correct, and that you accept these terms on behalf of everyone in your booking.</p>
      </Section>
      <Section id="booking" title="2. Making a booking">
        <p>A booking is confirmed once payment has been accepted and the airline or supplier has confirmed it. You receive a booking reference straight away and your e-ticket or voucher by email; both are also in <Link href="/trips" className="text-brand underline">My trips</Link>.</p>
        <p>Names must match the passports or ID of the travellers exactly. Name corrections may not be possible or may be charged by the airline.</p>
      </Section>
      <Section id="prices" title="3. Prices and payment">
        <p>Prices are shown per booking and include all taxes and our service fees. Prices are live and may change until payment is completed. Card payments are processed by a secure payment provider; we never store your full card details.</p>
        <p>Some cruises are booked with a deposit. The balance is due by the date shown on your booking; if it is not paid, the cruise line may cancel the booking and keep the deposit.</p>
      </Section>
      <Section id="documents" title="4. Passports, visas and health">
        <p>You are responsible for holding a valid passport, any visas, and meeting the health and entry requirements of every country you visit or pass through. Check the requirements well before you travel.</p>
      </Section>
      <Section id="changes" title="5. Changes and cancellations">
        <p>Each fare or rate has its own rules, shown before you book. Refundable bookings can be cancelled in My trips; the refund follows the airline&apos;s or supplier&apos;s rules and goes back to the card you paid with. Non-refundable bookings are not refunded, but taxes that were not used may be.</p>
        <p>If an airline changes your schedule we tell you and you can accept the new times or cancel. To ask for any other change, <Link href="/contact" className="text-brand underline">contact us</Link>.</p>
      </Section>
      <Section id="suppliers" title="6. Airlines and suppliers">
        <p>Airline conditions of carriage and supplier terms also apply to your trip, including baggage allowances, check-in deadlines and no-show rules.</p>
      </Section>
      <Section id="liability" title="7. Our responsibility">
        <p>We are responsible for arranging your booking with reasonable skill and care. We are not responsible for the services provided by airlines and suppliers, or for events beyond our control. Nothing in these terms limits rights you have by law.</p>
      </Section>
      <Section id="complaints" title="8. Complaints">
        <p>If something goes wrong, tell us as soon as possible at {contact} or through our <Link href="/contact" className="text-brand underline">contact page</Link>, quoting your booking reference. We reply within 24 hours.</p>
      </Section>
      <Section id="law" title="9. Governing law">
        <p>These terms are governed by the law of the country where {name} is established. You may also bring a claim in the courts where you live.</p>
      </Section>
    </InfoPage>
  );
}
