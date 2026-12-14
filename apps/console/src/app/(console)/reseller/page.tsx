import type { Schemas } from "@flyzenia/web-core/server";
import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { Loading } from "../desk/ui";
import { referPartner, setAccountReference, setBranding, setTerms } from "./actions";
import { Refused, TermsFields, termsText } from "./ui";

export default function NetworkPage() {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Reseller network</h1>
      <Suspense fallback={<Loading />}><Network /></Suspense>
    </div>
  );
}

async function Network() {
  const api = await serverApi();
  const { data: n, error } = await api.GET("/v1/reseller/network");
  if (!n) return <Refused error={error} />;
  const direct = n.downstream.filter((d) => d.depth === 1);
  return (
    <div className="flex flex-col gap-8 text-sm">
      <p className="max-w-3xl text-slate-600">
        Partners below you sell through you. Your markup for each partner directly below you is added to their cost
        when they price a flight. It is paid into your wallet with your earnings when their booking is ticketed.
        Partners further down also pay the markups of everyone above them.
      </p>

      {n.upstream.length > 0 && (
        <section>
          <h2 className="mb-2 font-semibold">You sell through</h2>
          <ul>
            {n.upstream.map((u) => (
              <li key={u.partner_code}>
                {u.name} ({u.partner_code}){u.depth === 1 ? ` · your terms: ${termsText(u.terms)}` : " · above your partner"}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="flex flex-col gap-3">
        <h2 className="font-semibold">Partners below you</h2>
        {n.downstream.length === 0 ? <p className="text-slate-500">None yet.</p> : (
          <table className="max-w-5xl">
            <thead>
              <tr className="text-left text-slate-500">
                <th className="pr-4">Partner</th><th className="pr-4">Type</th><th className="pr-4">Status</th>
                <th className="pr-4">Below</th><th className="pr-4">Your reference</th><th className="pr-4">Your terms</th><th className="pr-4">Own brand</th><th>Since</th>
              </tr>
            </thead>
            <tbody>
              {n.downstream.map((d) => (
                <tr key={d.partner_id} className="border-t">
                  <td className="py-1.5 pr-4">{"— ".repeat(d.depth - 1)}{d.name} <span className="text-slate-500">({d.partner_code})</span></td>
                  <td className="pr-4">{d.relationship_type.replace("_", "-")}</td>
                  <td className="pr-4">{d.status.replace("_", " ")}</td>
                  <td className="pr-4">{d.depth === 1 ? "you" : d.parent_name}</td>
                  <td className="pr-4">{d.account_reference ?? "—"}</td>
                  <td className="pr-4">{d.depth === 1 ? termsText(d.terms) : <span className="text-slate-500">set by {d.parent_name}</span>}</td>
                  <td className="pr-4">{d.depth === 1 ? (d.allow_branding ? "allowed" : "your brand") : <span className="text-slate-500">set by {d.parent_name}</span>}</td>
                  <td className="text-slate-500">{when(d.created_at).slice(0, 10)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="text-slate-500">
          See their sales on <Link href="/reseller/bookings" className="font-medium text-indigo-600 hover:underline">Downstream sales</Link> and
          your earnings on the <Link href="/reseller/statement" className="font-medium text-indigo-600 hover:underline">Reseller statement</Link>.
        </p>
      </section>

      {n.can_manage && direct.length > 0 && (
        <section className="flex flex-col gap-3">
          <h2 className="font-semibold">Terms for partners directly below you</h2>
          {direct.map((d) => <DirectPartner key={d.partner_id} d={d} currency={n.currency} />)}
        </section>
      )}

      {n.can_refer ? (
        <details className="max-w-4xl rounded-lg border p-3">
          <summary className="cursor-pointer font-medium">Refer a new partner</summary>
          <p className="mt-2 text-slate-500">
            The platform team verifies the company and invites its owner. Your terms apply once it is active. It sells
            in {n.currency}, like you.
          </p>
          <ActionForm action={referPartner} className="mt-3 flex flex-col gap-3">
            <div className="grid grid-cols-3 gap-3">
              <Field label="Type">
                <select name="relationship_type" className={inputClass}>
                  <option value="sub_agent">Sub-agent (agency)</option>
                  <option value="sub_reseller">Sub-reseller (wholesaler)</option>
                  <option value="corporate_client">Corporate client (company you manage travel for)</option>
                </select>
              </Field>
              <Field label="Legal name"><input name="legal_name" required minLength={2} className={inputClass} /></Field>
              <Field label="Trading name"><input name="trading_name" className={inputClass} /></Field>
              <Field label="Country (2 letters)"><input name="country" required maxLength={2} defaultValue="GB" className={`${inputClass} uppercase`} /></Field>
              <Field label="Contact name"><input name="contact_name" required minLength={2} className={inputClass} /></Field>
              <Field label="Contact email"><input name="contact_email" type="email" required className={inputClass} /></Field>
              <Field label="Contact phone"><input name="contact_phone" className={inputClass} /></Field>
              <Field label="Company number"><input name="registration_number" className={inputClass} /></Field>
              <Field label="Your reference for them"><input name="account_reference" maxLength={60} className={inputClass} /></Field>
            </div>
            <div className="flex flex-wrap items-end gap-3"><TermsFields /></div>
            <label className="flex items-center gap-2">
              <input type="checkbox" name="allow_branding" />
              Let them use their own brand (logo, name, contact details) on their customers&apos; documents and emails
            </label>
            <Field label="Note for the platform team"><input name="message" maxLength={2000} className={inputClass} /></Field>
            <div><Submit>Refer partner</Submit></div>
          </ActionForm>
        </details>
      ) : n.can_manage && !n.hierarchy_enabled ? (
        <p className="text-slate-500">To add partners below you, ask your account manager to enable a reseller network for your account.</p>
      ) : null}
    </div>
  );
}

async function DirectPartner({ d, currency }: { d: Schemas["DownstreamPartner"]; currency: string }) {
  const api = await serverApi();
  const { data: history } = await api.GET("/v1/reseller/downstream/{partner_id}/terms", {
    params: { path: { partner_id: d.partner_id } },
  });
  const past = (history ?? []).filter((t) => t.effective_to);
  return (
    <div className="max-w-4xl rounded-lg border p-3">
      <div className="mb-2 font-medium">{d.name} · now {termsText(d.terms)}</div>
      <ActionForm action={setTerms} className="flex flex-wrap items-end gap-3">
        <input type="hidden" name="partner_id" value={d.partner_id} />
        <TermsFields t={d.terms} />
        <Submit>Save terms</Submit>
      </ActionForm>
      <ActionForm action={setBranding} className="mt-3 flex items-center gap-3">
        <input type="hidden" name="partner_id" value={d.partner_id} />
        <input type="hidden" name="allow_branding" value={d.allow_branding ? "false" : "true"} />
        <span>
          {d.allow_branding
            ? "They may use their own brand (logo, name, contact details) on their customers' documents and emails."
            : "Their customers see your brand (or the platform's, if you have none)."}
        </span>
        <Submit tone="plain">{d.allow_branding ? "Withdraw own branding" : "Allow own branding"}</Submit>
      </ActionForm>
      <ActionForm action={setAccountReference} className="mt-3 flex items-end gap-2">
        <input type="hidden" name="partner_id" value={d.partner_id} />
        <Field label="Your reference"><input name="account_reference" maxLength={60} defaultValue={d.account_reference ?? ""} className={`${inputClass} w-48`} /></Field>
        <Submit tone="plain">Save reference</Submit>
      </ActionForm>
      {past.length > 0 && (
        <details className="mt-2">
          <summary className="cursor-pointer text-slate-500">Earlier terms ({past.length})</summary>
          <ul className="mt-1 text-slate-600">
            {past.map((t) => (
              <li key={t.id}>{when(t.effective_from)} – {when(t.effective_to)} · {termsText(t)}{t.created_by_name ? ` · by ${t.created_by_name}` : ""}</li>
            ))}
          </ul>
        </details>
      )}
      <p className="mt-1 text-xs text-slate-500">Amounts are in {currency}. Changes apply to new searches; prices already quoted keep their terms.</p>
    </div>
  );
}
