import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { AddressFields, Checklist, PartnerStatusBadge, ROLE_LABELS } from "@/components/partner-ui";
import { when } from "@/lib/format";
import { updateProfile, uploadDocument } from "./actions";
import { crmHref } from "@/lib/paths";

const STATUS_HELP: Record<string, string> = {
  applied: "Your application is waiting for our team.",
  under_review: "We are reviewing your account. Complete your company profile and upload verification documents below.",
  active: "Your account is active.",
  suspended: "Your account is suspended. Bookings and user management are unavailable; please contact support.",
  rejected: "Your application was not approved.",
  closed: "This account is closed.",
};

export default function CompanyPage() {
  return (
    <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
      <Company />
    </Suspense>
  );
}

async function Company() {
  const api = await serverApi();
  const { data: p } = await api.GET("/v1/partner");
  if (!p) return <p className="text-sm text-slate-600">This account does not belong to a partner.</p>;
  const { data: docs } = await api.GET("/v1/partner/documents");
  const pr = p.profile;
  const editable = p.can_manage_profile;

  return (
    <div className="flex flex-col gap-8">
      <header className="flex flex-col gap-2">
        <div className="flex items-center gap-3">
          <h1 className="text-2xl font-semibold">{p.trading_name ?? p.legal_name}</h1>
          <PartnerStatusBadge status={p.status} />
        </div>
        <p className="text-sm text-slate-600"><span className="font-mono">{p.partner_code}</span> · {p.partner_type} · {p.legal_name}</p>
        <p className="text-sm">{STATUS_HELP[p.status]}{p.status_reason && <> Reason: {p.status_reason}</>}</p>
        <p className="text-sm text-slate-600">
          Your roles: {p.my_roles.map((r) => `${ROLE_LABELS[r.role_code] ?? r.role_code}${r.scope_type !== "partner" ? ` (${r.scope_name})` : ""}`).join(", ") || "none"}
        </p>
      </header>

      <section>
        <h2 className="mb-2 font-semibold">Onboarding</h2>
        <Checklist steps={p.onboarding} />
      </section>

      <section>
        <h2 className="mb-2 font-semibold">Company profile</h2>
        <ActionForm action={updateProfile} className="grid max-w-4xl grid-cols-3 gap-3">
          <fieldset disabled={!editable} className="contents">
            <Field label="Trading name"><input name="trading_name" defaultValue={p.trading_name ?? ""} className={inputClass} /></Field>
            <Field label="Website"><input name="website" defaultValue={pr.website ?? ""} className={inputClass} /></Field>
            <Field label="Contact name"><input name="contact_name" defaultValue={pr.contact_name} className={inputClass} /></Field>
            <Field label="Contact email"><input name="contact_email" type="email" defaultValue={pr.contact_email} className={inputClass} /></Field>
            <Field label="Contact phone"><input name="contact_phone" defaultValue={pr.contact_phone ?? ""} className={inputClass} /></Field>
            <Field label="Company registration no."><input name="registration_number" defaultValue={pr.registration_number ?? ""} className={inputClass} /></Field>
            <Field label="Tax id"><input name="tax_id" defaultValue={pr.tax_id ?? ""} className={inputClass} /></Field>
            <Field label="IATA number"><input name="iata_number" defaultValue={pr.iata_number ?? ""} className={inputClass} /></Field>
            <AddressFields value={pr.address} />
            {editable && <div className="col-span-3"><Submit>Save profile</Submit></div>}
          </fieldset>
        </ActionForm>
        {pr.agreement_reference && <p className="mt-2 text-sm text-slate-600">Agreement {pr.agreement_reference}{pr.agreement_signed_at && `, signed ${pr.agreement_signed_at}`}</p>}
      </section>

      <section className="flex flex-col gap-3">
        <h2 className="font-semibold">Verification documents</h2>
        {!docs?.length ? <p className="text-sm text-slate-500">Nothing uploaded yet.</p> : (
          <table className="text-sm">
            <thead><tr className="text-left text-slate-500"><th className="pr-4">Type</th><th className="pr-4">File</th><th className="pr-4">Uploaded</th><th>Status</th></tr></thead>
            <tbody>
              {docs.map((d) => (
                <tr key={d.id} className="border-t">
                  <td className="py-1.5 pr-4">{d.doc_type.replaceAll("_", " ")}</td>
                  <td className="pr-4"><a className="font-medium text-indigo-600 hover:underline" href={crmHref(`/documents/${d.id}`)} target="_blank" rel="noreferrer">{d.file_name}</a></td>
                  <td className="pr-4 text-slate-500">{when(d.created_at)}</td>
                  <td>{d.status}{d.review_note && <span className="text-slate-500"> — {d.review_note}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {editable && (
          <ActionForm action={uploadDocument} className="flex flex-wrap items-end gap-3">
            <Field label="Document type">
              <select name="doc_type" className={inputClass}>
                <option value="business_registration">Business registration</option>
                <option value="tax_certificate">Tax certificate</option>
                <option value="iata_certificate">IATA certificate</option>
                <option value="agreement">Signed agreement</option>
                <option value="id_proof">Director ID</option>
                <option value="other">Other</option>
              </select>
            </Field>
            <Field label="File (PDF, PNG or JPEG, up to 10 MB; checked for viruses)">
              <input name="file" type="file" required accept="application/pdf,image/png,image/jpeg" className="text-sm" />
            </Field>
            <Submit>Upload</Submit>
          </ActionForm>
        )}
      </section>
    </div>
  );
}
