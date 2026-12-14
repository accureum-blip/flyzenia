import type { Schemas } from "@flyzenia/web-core/server";
import { money } from "@/lib/format";

type Fare = Schemas["FareTermsOut"];
type Rule = Fare["changes"];

/** What the airline allows before departure, for the whole booking (all passengers), in the shopper's currency. */
function ruleText(rule: Rule | undefined, fee: string | null | undefined, currency: string, allowed: string): string {
  switch (rule) {
    case "free": return `${allowed} free of charge`;
    case "fee": return `${allowed} for a fee of ${money(fee ?? "0", currency)}`;
    case "not_allowed": return "Not allowed";
    default: return "Ask us before booking: the airline has not told us";
  }
}

export function fareRuleLines(fare: Fare, currency: string): { label: string; text: string }[] {
  const cancellation = fare.cancellation === "not_allowed"
    ? "Non-refundable: only unused airport taxes can be claimed back"
    : ruleText(fare.cancellation, fare.cancellation_fee, currency, "Refundable");
  return [
    { label: "Fare", text: fare.brand },
    { label: "Changes", text: ruleText(fare.changes, fare.change_fee, currency, "Date and time changes") },
    { label: "Cancellation", text: cancellation },
    { label: "Checked bags", text: fare.checked_bags ? `${fare.checked_bags} per passenger` : "None included" },
    { label: "Cabin bags", text: fare.cabin_bags ? `${fare.cabin_bags} per passenger` : "Personal item only" },
  ];
}

const NOTE = "Fees are for the whole booking, before departure, plus any difference in fare. After departure the airline's own rules apply.";

/** Collapsed "Fare rules" row for result cards. */
export function FareRulesDisclosure({ fare, currency }: { fare: Fare; currency: string }) {
  return (
    <details className="group/rules border-t text-sm">
      <summary className="flex cursor-pointer list-none items-center gap-1 px-5 py-2.5 font-medium text-brand sm:px-7">
        Fare rules
        <span aria-hidden className="transition group-open/rules:rotate-180">⌄</span>
      </summary>
      <div className="px-5 pb-4 sm:px-7"><FareRulesList fare={fare} currency={currency} /></div>
    </details>
  );
}

export function FareRulesList({ fare, currency }: { fare: Fare; currency: string }) {
  return (
    <>
      <dl className="grid gap-x-6 gap-y-1.5 sm:grid-cols-[9rem_1fr]">
        {fareRuleLines(fare, currency).map((l) => (
          <div key={l.label} className="contents">
            <dt className="text-slate-500">{l.label}</dt>
            <dd className="text-slate-800">{l.text}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-2 text-xs text-slate-500">{NOTE}</p>
    </>
  );
}
