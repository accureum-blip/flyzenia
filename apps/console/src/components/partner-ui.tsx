import type { Schemas } from "@flyzenia/web-core/server";
import { Field, inputClass } from "./action-form";

export function PartnerStatusBadge({ status }: { status: string }) {
  const tone = status === "active" ? "bg-green-100 text-green-800"
    : ["rejected", "closed"].includes(status) ? "bg-gray-200 text-gray-700"
    : status === "suspended" ? "bg-red-100 text-red-800" : "bg-amber-100 text-amber-800";
  return <span className={`rounded-lg px-2 py-0.5 text-xs font-medium ${tone}`}>{status.replaceAll("_", " ")}</span>;
}

export function Checklist({ steps }: { steps: Schemas["OnboardingStep"][] }) {
  return (
    <ol className="flex flex-col gap-1 text-sm">
      {steps.map((s) => (
        <li key={s.key} className={s.done ? "text-green-800" : "text-gray-600"}>
          <span aria-hidden className="mr-2">{s.done ? "✓" : "○"}</span>
          {s.label}
          <span className="sr-only">{s.done ? " (done)" : " (to do)"}</span>
        </li>
      ))}
    </ol>
  );
}

export function AddressFields({ value }: { value?: Schemas["Address"] }) {
  return (
    <>
      <Field label="Address line 1"><input name="address_line1" defaultValue={value?.line1 ?? ""} className={inputClass} /></Field>
      <Field label="Address line 2"><input name="address_line2" defaultValue={value?.line2 ?? ""} className={inputClass} /></Field>
      <Field label="City"><input name="address_city" defaultValue={value?.city ?? ""} className={inputClass} /></Field>
      <Field label="Region"><input name="address_region" defaultValue={value?.region ?? ""} className={inputClass} /></Field>
      <Field label="Postal code"><input name="address_postal_code" defaultValue={value?.postal_code ?? ""} className={inputClass} /></Field>
      <Field label="Country (ISO)"><input name="address_country" maxLength={2} defaultValue={value?.country ?? ""} className={inputClass} /></Field>
    </>
  );
}

export const ROLE_LABELS: Record<string, string> = {
  partner_owner: "Partner owner", partner_admin: "Partner admin", branch_manager: "Branch manager",
  team_manager: "Team manager", travel_agent: "Travel agent", corporate_travel_manager: "Corporate travel manager",
  corporate_approver: "Corporate approver", corporate_traveller: "Corporate traveller", reseller_admin: "Reseller admin",
  reseller_agent: "Reseller agent", partner_finance_user: "Finance user",
};

/** Roles available per partner type, with the scope each role is assigned at (mirrors the API). */
export const ROLES_BY_TYPE: Record<string, { code: string; scope: "partner" | "branch" | "team" }[]> = {
  agency: [
    { code: "partner_admin", scope: "partner" }, { code: "travel_agent", scope: "partner" },
    { code: "branch_manager", scope: "branch" }, { code: "team_manager", scope: "team" },
    { code: "partner_finance_user", scope: "partner" }, { code: "partner_owner", scope: "partner" },
  ],
  corporate: [
    { code: "corporate_travel_manager", scope: "partner" }, { code: "corporate_approver", scope: "partner" },
    { code: "corporate_traveller", scope: "partner" }, { code: "partner_admin", scope: "partner" },
    { code: "partner_finance_user", scope: "partner" }, { code: "partner_owner", scope: "partner" },
  ],
  wholesaler: [
    { code: "reseller_admin", scope: "partner" }, { code: "reseller_agent", scope: "partner" },
    { code: "partner_admin", scope: "partner" }, { code: "branch_manager", scope: "branch" },
    { code: "team_manager", scope: "team" }, { code: "partner_finance_user", scope: "partner" },
    { code: "partner_owner", scope: "partner" },
  ],
};
