import Link from "next/link";
import { Suspense } from "react";
import { InfoPage } from "@/components/info-page";
import { currentTenant } from "@/lib/tenant";

export default function HelpPage() {
  return <Suspense fallback={<p className="text-slate-500">Loading…</p>}><Help /></Suspense>;
}

const GROUPS: { id: string; title: string; items: [string, string][] }[] = [
  { id: "booking", title: "Booking", items: [
    ["How do I know my booking is confirmed?", "You get a booking reference on screen and by email as soon as you pay. When the airline issues your tickets the status in My trips changes to Ticketed and your e-ticket is ready to download."],
    ["Can I book for other people?", "Yes. Enter each traveller's details exactly as on their passport. Signed-in customers can save travellers to pick them next time."],
    ["I booked as a guest. How do I find my booking?", "Use Find my booking with your reference and email address. You can also create an account from the booking to keep it with you."],
  ] },
  { id: "tickets", title: "Tickets, PNR and receipts", items: [
    ["Where is my e-ticket?", "Open the trip in My trips and choose Download e-ticket, or Print. The same PDF is emailed to you when the tickets are issued."],
    ["What is a PNR?", "The airline's own booking reference (Passenger Name Record). It is shown on your trip and e-ticket, and you can use it on the airline's website to check in or choose seats."],
    ["How do I get a receipt or invoice?", "Every paid booking has a receipt in My trips and under Tickets & receipts in your account, listing the fare, taxes, fees, extras and payments."],
  ] },
  { id: "changes", title: "Changes and cancellations", items: [
    ["Can I cancel?", "Refundable bookings can be cancelled from My trips; the refund goes back to the card you paid with. Non-refundable fares are not refunded."],
    ["Can I change a name or date?", "Contact us with your booking reference. We check with the airline or supplier and tell you of any cost before anything changes."],
    ["The airline changed my flight. What now?", "We email you and show the new times on your trip. Accept them in My trips or, if they no longer work for you, cancel."],
  ] },
  { id: "payment", title: "Payments", items: [
    ["Which cards do you accept?", "Visa, Mastercard and American Express. The price you see includes taxes and our fees."],
    ["My payment failed. Was I charged?", "No. A declined payment is not taken. You can try again from the booking in My trips."],
  ] },
];

async function Help() {
  const t = await currentTenant();
  if (!t) return null;
  return (
    <InfoPage eyebrow="Help centre" title="How can we help?" toc={GROUPS.map((g) => [g.id, g.title] as [string, string])}
              intro="Answers to common questions about bookings, tickets, changes and payments.">
      <div className="grid gap-3 sm:grid-cols-3">
        {[["/trips", "My trips", "See bookings, tickets and receipts"], ["/find-booking", "Find my booking", "Booked as a guest? Look it up"],
          ["/contact", "Contact us", "Our team replies within 24 hours"]].map(([href, title, text]) => (
          <Link key={href} href={href} className="rounded-2xl border bg-white p-4 transition hover:border-brand/40 hover:shadow-md">
            <span className="block font-semibold text-slate-900">{title}</span>
            <span className="text-sm text-slate-500">{text}</span>
          </Link>
        ))}
      </div>
      {GROUPS.map((g) => (
        <section key={g.id} id={g.id} className="scroll-mt-24 flex flex-col gap-2">
          <h2 className="text-xl font-semibold text-slate-900">{g.title}</h2>
          {g.items.map(([q, a]) => (
            <details key={q} className="group rounded-xl border bg-white px-4 py-3">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-4 font-medium text-slate-900">
                {q}<span className="text-brand transition group-open:rotate-45">+</span>
              </summary>
              <p className="mt-2 text-slate-600">{a}</p>
            </details>
          ))}
        </section>
      ))}
    </InfoPage>
  );
}
