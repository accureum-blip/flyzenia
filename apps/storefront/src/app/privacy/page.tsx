import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { InfoPage, Section } from "@/components/info-page";
import { currentTenant } from "@/lib/tenant";

export default function PrivacyPage() {
  return <Suspense fallback={<p className="text-slate-500">Loading…</p>}><Privacy /></Suspense>;
}

const TOC: [string, string][] = [
  ["collect", "What we collect"], ["use", "How we use it"], ["share", "Who we share it with"], ["keep", "How long we keep it"],
  ["security", "Security"], ["rights", "Your rights"], ["cookies", "Cookies"], ["contact", "Contact"],
];

/** Standard privacy notice in the brand's name. A brand that sets its own privacy URL sends visitors there. */
async function Privacy() {
  const t = await currentTenant();
  if (!t) return null;
  const b = t.branding;
  if (b.privacy_url) redirect(b.privacy_url);
  const name = b.display_name;
  return (
    <InfoPage eyebrow="Legal" title="Privacy policy" toc={TOC}
              intro={<>How {name} collects, uses and protects your personal information.</>}>
      <Section id="collect" title="What we collect">
        <ul className="list-disc pl-5">
          <li>Contact details: name, email address and phone number.</li>
          <li>Traveller details needed by airlines and suppliers: names, dates of birth, nationality and passport details.</li>
          <li>Booking and payment records. Card details are handled by our payment provider and never stored by us.</li>
          <li>How you use this website, through the cookies described below.</li>
        </ul>
      </Section>
      <Section id="use" title="How we use it">
        <p>To make and manage your bookings, send your tickets and updates, take payment, give you support, meet legal and tax obligations, and prevent fraud. We only send marketing if you agree to it, and you can opt out at any time.</p>
      </Section>
      <Section id="share" title="Who we share it with">
        <p>Airlines, hotels and other suppliers in your booking; payment providers; and, where the law requires, authorities such as border agencies (for example passenger data on international flights). We do not sell your personal information.</p>
      </Section>
      <Section id="keep" title="How long we keep it">
        <p>Booking records are kept for as long as tax and accounting law requires. Saved travellers stay in your account until you remove them or close your account.</p>
      </Section>
      <Section id="security" title="Security">
        <p>Your data is sent over encrypted connections. Passport numbers are stored encrypted and only the last four characters are ever shown.</p>
      </Section>
      <Section id="rights" title="Your rights">
        <p>You can ask to see, correct or delete your personal information, or object to how we use it. Many details can be changed yourself in <Link href="/account/profile" className="text-brand underline">your account</Link>.</p>
      </Section>
      <Section id="cookies" title="Cookies">
        <p>We use essential cookies to keep you signed in, remember your currency and complete bookings. We also remember which marketing link brought you here so we can credit our partners. We do not use advertising cookies.</p>
      </Section>
      <Section id="contact" title="Contact">
        <p>For any privacy question, write to {b.support_email ?? "us"} or use our <Link href="/contact" className="text-brand underline">contact page</Link>.</p>
      </Section>
    </InfoPage>
  );
}
