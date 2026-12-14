import type { Schemas } from "@flyzenia/web-core/server";
import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { InviteForm } from "@/components/invite-form";
import { AddressFields, Checklist, PartnerStatusBadge, ROLE_LABELS } from "@/components/partner-ui";
import { EarningsStatement, FundsCards, RulesTable, TransactionsTable } from "@/components/funds-ui";
import { when } from "@/lib/format";
import { TermsFields } from "../../reseller/ui";
import { permissionCodes, requireMe } from "@/lib/session";
import { adjustWallet, payOutEarnings, setCredit, settleCredit } from "../../finance/actions";
import { assignProfile } from "../../pricing/actions";
import { crmHref } from "@/lib/paths";
import {
  addRelationship, removeRelationship, reviewDocument, staffSetTerms, staffInvitationAction, staffInvite, staffMemberStatus,
  transition, updatePartner, updateSettings,
} from "../actions";

type Partner = Schemas["PartnerDetail"];

// Lifecycle actions offered per status, with whether a reason is required.
const ACTIONS: Record<string, { action: string; label: string; reason: boolean; tone: "primary" | "danger" | "plain" }[]> = {
  applied: [
    { action: "start_review", label: "Start review & invite owner", reason: false, tone: "primary" },
    { action: "reject", label: "Reject", reason: true, tone: "danger" },
  ],
  under_review: [
    { action: "activate", label: "Activate", reason: false, tone: "primary" },
    { action: "reject", label: "Reject", reason: true, tone: "danger" },
  ],
  active: [
    { action: "suspend", label: "Suspend", reason: true, tone: "danger" },
    { action: "close", label: "Close account", reason: true, tone: "plain" },
  ],
  suspended: [
    { action: "reinstate", label: "Reinstate", reason: false, tone: "primary" },
    { action: "close", label: "Close account", reason: true, tone: "plain" },
  ],
};

export default function PartnerPage({ params }: PageProps<"/partners/[id]">) {
  return (
    <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
      <PartnerDetail params={params} />
    </Suspense>
  );
}

async function PartnerDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const { data: p, response } = await api.GET("/v1/admin/partners/{partner_id}", { params: { path: { partner_id: id } } });
  if (response.status === 404) notFound();
  if (!p) return <p className="text-sm text-red-600">You do not have access to partner accounts.</p>;

  return (
    <div className="flex flex-col gap-8">
      <header className="flex flex-col gap-2">
        <Link href="/partners" className="text-sm font-medium text-indigo-600 hover:underline">← Partner accounts</Link>
        <div className="flex items-center gap-3">
          <h1 className="text-2xl font-semibold">{p.trading_name ?? p.legal_name}</h1>
          <PartnerStatusBadge status={p.status} />
        </div>
        <p className="text-sm text-slate-600">
          <span className="font-mono">{p.partner_code}</span> · {p.partner_type} · {p.legal_name} · {p.country} · {p.currency}
          {" "}· via {p.created_via} · created {when(p.created_at)}
          {p.approved_at && <> · approved {when(p.approved_at)}</>}
        </p>
        {p.status_reason && <p className="text-sm text-red-700">Reason: {p.status_reason}</p>}
        <nav className="flex gap-4 text-sm">
          <Link href={`/partners/${p.id}/activity`} className="font-medium text-indigo-600 hover:underline">View partner activity →</Link>
          {p.partner_type === "corporate" && (
            <Link href={`/partners/${p.id}/corporate`} className="font-medium text-indigo-600 hover:underline">Corporate set-up →</Link>
          )}
        </nav>
      </header>

      <section className="grid grid-cols-[1fr_1fr] gap-8">
        <div>
          <h2 className="mb-2 font-semibold">Onboarding</h2>
          <Checklist steps={p.onboarding} />
        </div>
        <div className="flex flex-col gap-3">
          <h2 className="font-semibold">Lifecycle</h2>
          {(ACTIONS[p.status] ?? []).map((a) => (
            <ActionForm key={a.action} action={transition} className="flex flex-wrap items-center gap-2">
              <input type="hidden" name="partner_id" value={p.id} />
              <input type="hidden" name="action" value={a.action} />
              {a.reason && <input name="reason" required placeholder="Reason (sent to the partner)" className={`${inputClass} w-72`} />}
              <Submit tone={a.tone}>{a.label}</Submit>
            </ActionForm>
          ))}
          {!(p.status in ACTIONS) && <p className="text-sm text-slate-500">No further changes for a {p.status} partner.</p>}
        </div>
      </section>

      <Documents p={p} />
      <Members p={p} />
      <ProfileForm p={p} />
      <SettingsForm p={p} />
      <Suspense fallback={<p className="text-sm text-slate-400">Loading commercials…</p>}>
        <Commercials p={p} />
      </Suspense>
      <Organisation p={p} />
      <Relationships p={p} />
      <p className="text-sm"><Link className="font-medium text-indigo-600 hover:underline" href={`/audit?resource_type=partner&resource_id=${p.id}`}>Audit history</Link></p>
    </div>
  );
}

function Documents({ p }: { p: Partner }) {
  return (
    <section>
      <h2 className="mb-2 font-semibold">Verification documents</h2>
      {p.documents.length === 0 ? <p className="text-sm text-slate-500">Nothing uploaded yet.</p> : (
        <table className="text-sm">
          <thead><tr className="text-left text-slate-500"><th className="pr-4">Type</th><th className="pr-4">File</th><th className="pr-4">Uploaded</th><th className="pr-4">Status</th><th>Review</th></tr></thead>
          <tbody>
            {p.documents.map((d) => (
              <tr key={d.id} className="border-t align-top">
                <td className="py-1.5 pr-4">{d.doc_type.replaceAll("_", " ")}</td>
                <td className="pr-4"><a className="font-medium text-indigo-600 hover:underline" href={crmHref(`/documents/${d.id}?partner=${p.id}`)} target="_blank" rel="noreferrer">{d.file_name}</a> <span className="text-slate-400">({Math.ceil(d.size_bytes / 1024)} KB)</span>
                  <div className="text-xs">{d.scan_status === "clean" ? <span className="text-emerald-700">✓ Virus-scanned</span> : <span className="text-amber-700">⚠ Not virus-scanned (uploaded before scanning) — open with care</span>}</div></td>
                <td className="pr-4 text-slate-500">{when(d.created_at)}</td>
                <td className="pr-4">{d.status}{d.review_note && <div className="text-xs text-slate-500">{d.review_note}</div>}</td>
                <td>
                  <ActionForm action={reviewDocument} className="flex items-center gap-2">
                    <input type="hidden" name="partner_id" value={p.id} />
                    <input type="hidden" name="document_id" value={d.id} />
                    <input name="note" placeholder="Note (required to reject)" className={`${inputClass} w-56`} />
                    <button name="status" value="approved" className="rounded-lg border px-2 py-1 text-xs">Approve</button>
                    <button name="status" value="rejected" className="rounded-lg border border-red-300 px-2 py-1 text-xs text-red-700">Reject</button>
                  </ActionForm>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function Members({ p }: { p: Partner }) {
  const pending = p.invitations.filter((i) => i.status === "pending");
  return (
    <section className="flex flex-col gap-3">
      <h2 className="font-semibold">Users</h2>
      <table className="text-sm">
        <thead><tr className="text-left text-slate-500"><th className="pr-4">Name</th><th className="pr-4">Email</th><th className="pr-4">Roles</th><th className="pr-4">Status</th><th /></tr></thead>
        <tbody>
          {p.members.map((m) => (
            <tr key={m.user_id} className="border-t">
              <td className="py-1.5 pr-4">{m.full_name ?? "—"}{m.job_title && <span className="text-slate-500"> · {m.job_title}</span>}</td>
              <td className="pr-4">{m.email}</td>
              <td className="pr-4">{m.roles.map((r) => `${ROLE_LABELS[r.role_code] ?? r.role_code}${r.scope_type !== "partner" ? ` @ ${r.scope_name}` : ""}`).join(", ")}</td>
              <td className="pr-4">{m.status}</td>
              <td>
                {m.status !== "invited" && (
                  <ActionForm action={staffMemberStatus}>
                    <input type="hidden" name="partner_id" value={p.id} />
                    <input type="hidden" name="user_id" value={m.user_id} />
                    <input type="hidden" name="op" value={m.status === "active" ? "deactivate" : "reactivate"} />
                    <Submit tone="plain">{m.status === "active" ? "Deactivate" : "Reactivate"}</Submit>
                  </ActionForm>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {pending.length > 0 && (
        <div>
          <h3 className="mb-1 text-sm font-medium">Pending invitations</h3>
          <ul className="flex flex-col gap-1 text-sm">
            {pending.map((i) => (
              <li key={i.id} className="flex items-center gap-3">
                <span>{i.email} — {ROLE_LABELS[i.role_code] ?? i.role_code}, sent {when(i.created_at)}</span>
                {(["resend", "revoke"] as const).map((op) => (
                  <ActionForm key={op} action={staffInvitationAction} className="flex items-center gap-2">
                    <input type="hidden" name="partner_id" value={p.id} />
                    <input type="hidden" name="invitation_id" value={i.id} />
                    <input type="hidden" name="op" value={op} />
                    <Submit tone="plain">{op === "resend" ? "Resend" : "Revoke"}</Submit>
                  </ActionForm>
                ))}
              </li>
            ))}
          </ul>
        </div>
      )}
      {!["rejected", "closed"].includes(p.status) && (
        <Suspense>
          <StaffInvite p={p} />
        </Suspense>
      )}
    </section>
  );
}

async function StaffInvite({ p }: { p: Partner }) {
  return (
    <details>
      <summary className="cursor-pointer text-sm text-indigo-600">Invite a user</summary>
      <div className="mt-3">
        <InviteForm action={staffInvite} partnerType={p.partner_type} branches={p.branches} actionKey={newActionKey()} partnerId={p.id} />
      </div>
    </details>
  );
}

function ProfileForm({ p }: { p: Partner }) {
  const pr = p.profile;
  return (
    <section>
      <h2 className="mb-2 font-semibold">Profile & agreement</h2>
      <ActionForm action={updatePartner} className="grid max-w-4xl grid-cols-3 gap-3">
        <input type="hidden" name="partner_id" value={p.id} />
        <Field label="Legal name"><input name="legal_name" defaultValue={p.legal_name} className={inputClass} /></Field>
        <Field label="Trading name"><input name="trading_name" defaultValue={p.trading_name ?? ""} className={inputClass} /></Field>
        <Field label="Website"><input name="website" defaultValue={pr.website ?? ""} className={inputClass} /></Field>
        <Field label="Contact name"><input name="contact_name" defaultValue={pr.contact_name} className={inputClass} /></Field>
        <Field label="Contact email"><input name="contact_email" type="email" defaultValue={pr.contact_email} className={inputClass} /></Field>
        <Field label="Contact phone"><input name="contact_phone" defaultValue={pr.contact_phone ?? ""} className={inputClass} /></Field>
        <Field label="Registration no."><input name="registration_number" defaultValue={pr.registration_number ?? ""} className={inputClass} /></Field>
        <Field label="Tax id"><input name="tax_id" defaultValue={pr.tax_id ?? ""} className={inputClass} /></Field>
        <Field label="IATA number"><input name="iata_number" defaultValue={pr.iata_number ?? ""} className={inputClass} /></Field>
        <AddressFields value={pr.address} />
        <Field label="Agreement reference"><input name="agreement_reference" defaultValue={pr.agreement_reference ?? ""} className={inputClass} /></Field>
        <Field label="Agreement signed"><input name="agreement_signed_at" type="date" defaultValue={pr.agreement_signed_at ?? ""} className={inputClass} /></Field>
        <Field label="Risk rating">
          <select name="risk_rating" defaultValue={pr.risk_rating ?? ""} className={inputClass}>
            <option value="">—</option><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option>
          </select>
        </Field>
        <div className="col-span-3">
          <Field label="Internal notes (never shown to the partner)"><textarea name="notes" rows={3} defaultValue={pr.notes ?? ""} className={inputClass} /></Field>
        </div>
        <div><Submit>Save profile</Submit></div>
      </ActionForm>
    </section>
  );
}

function SettingsForm({ p }: { p: Partner }) {
  const s = p.settings;
  const check = (name: string, label: string, on: boolean) => (
    <label className="flex items-center gap-2 text-sm"><input type="checkbox" name={name} defaultChecked={on} /> {label}</label>
  );
  return (
    <section>
      <h2 className="mb-2 font-semibold">Settings</h2>
      <ActionForm action={updateSettings} className="grid max-w-3xl grid-cols-2 gap-3">
        <input type="hidden" name="partner_id" value={p.id} />
        {check("branches_enabled", "Branches enabled", s.branches_enabled)}
        {check("teams_enabled", "Teams enabled (needs branches)", s.teams_enabled)}
        {check("hierarchy_enabled", "May have downstream partners", s.hierarchy_enabled)}
        {check("require_mfa", "Require MFA for its users", s.require_mfa)}
        <fieldset className="col-span-2 flex flex-wrap gap-4 text-sm">
          <legend className="mb-1 text-slate-600">Payment methods</legend>
          {["customer_payment", "wallet", "credit", "invoice"].map((m) => (
            <label key={m} className="flex items-center gap-2">
              <input type="checkbox" name="payment_methods" value={m} defaultChecked={s.payment_methods.includes(m)} /> {m.replace("_", " ")}
            </label>
          ))}
        </fieldset>
        <Field label="Max booking amount"><input name="max_booking_amount" type="number" step="0.01" min="0" defaultValue={s.max_booking_amount ?? ""} className={inputClass} /></Field>
        <Field label="Daily booking limit"><input name="daily_booking_limit" type="number" min="1" defaultValue={s.daily_booking_limit ?? ""} className={inputClass} /></Field>
        <div><Submit>Save settings</Submit></div>
      </ActionForm>
    </section>
  );
}

function Organisation({ p }: { p: Partner }) {
  return (
    <section>
      <h2 className="mb-2 font-semibold">Branches & teams</h2>
      {p.branches.length === 0 ? <p className="text-sm text-slate-500">None. The partner manages these from its own console once branches are enabled.</p> : (
        <ul className="flex flex-col gap-1 text-sm">
          {p.branches.map((b) => (
            <li key={b.id}>
              <span className="font-medium">{b.name}</span>{b.code && <span className="text-slate-500"> ({b.code})</span>}
              {b.status !== "active" && <span className="text-slate-500"> · {b.status}</span>}
              {b.teams.length > 0 && <span className="text-slate-600"> — {b.teams.map((t) => t.name + (t.status !== "active" ? " (closed)" : "")).join(", ")}</span>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Staff edit of a relationship's reseller terms (the parent's markup on the child's sales). */
async function StaffTerms({ partnerId, relationshipId }: { partnerId: string; relationshipId: string }) {
  const [me, api] = await Promise.all([requireMe(), serverApi()]);
  if (!permissionCodes(me).includes("partners.manage")) return null;
  const { data } = await api.GET("/v1/admin/partners/{partner_id}/relationships/{relationship_id}/terms", {
    params: { path: { partner_id: partnerId, relationship_id: relationshipId } },
  });
  const current = data?.find((t) => !t.effective_to) ?? null;
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-indigo-600">Edit terms</summary>
      <ActionForm action={staffSetTerms} className="mt-2 flex flex-wrap items-end gap-3 rounded-lg border p-3">
        <input type="hidden" name="partner_id" value={partnerId} />
        <input type="hidden" name="relationship_id" value={relationshipId} />
        <TermsFields t={current} />
        <Submit>Save terms</Submit>
      </ActionForm>
    </details>
  );
}

function Relationships({ p }: { p: Partner }) {
  return (
    <section className="flex flex-col gap-2">
      <h2 className="font-semibold">Hierarchy</h2>
      {p.relationships.length === 0 ? <p className="text-sm text-slate-500">No parent or downstream partners.</p> : (
        <ul className="flex flex-col gap-1 text-sm">
          {p.relationships.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-3">
              {r.parent_partner_id === p.id
                ? <span>Parent of <Link className="font-medium text-indigo-600 hover:underline" href={`/partners/${r.child_partner_id}`}>{r.child_name}</Link> ({r.relationship_type.replace("_", " ")})
                    {r.account_reference ? ` · ref ${r.account_reference}` : ""}
                    {r.terms_markup_percent != null ? ` · terms ${Number(r.terms_markup_percent)} %${Number(r.terms_markup_fixed) > 0 ? ` + ${Number(r.terms_markup_fixed).toFixed(2)}${r.terms_per_passenger ? " per passenger" : " per booking"}` : ""}` : " · no terms"}
                    {r.terms_overrides > 0 && ` · ${r.terms_overrides} carrier/route rate${r.terms_overrides > 1 ? "s" : ""}`}</span>
                : <span>Child of <Link className="font-medium text-indigo-600 hover:underline" href={`/partners/${r.parent_partner_id}`}>{r.parent_name}</Link> ({r.relationship_type.replace("_", " ")})</span>}
              {r.parent_partner_id === p.id && <Suspense><StaffTerms partnerId={p.id} relationshipId={r.id} /></Suspense>}
              {r.parent_partner_id === p.id && (
                <ActionForm action={removeRelationship}>
                  <input type="hidden" name="partner_id" value={p.id} />
                  <input type="hidden" name="relationship_id" value={r.id} />
                  <Submit tone="plain">Detach</Submit>
                </ActionForm>
              )}
            </li>
          ))}
        </ul>
      )}
      {p.settings.hierarchy_enabled && (
        <ActionForm action={addRelationship} className="flex flex-wrap items-end gap-2">
          <input type="hidden" name="partner_id" value={p.id} />
          <Field label="Downstream partner id"><input name="child_partner_id" required className={`${inputClass} w-80 font-mono`} /></Field>
          <Field label="As">
            <select name="relationship_type" className={inputClass}>
              <option value="sub_agent">Sub-agent</option><option value="sub_reseller">Sub-reseller</option>
              <option value="corporate_client">Corporate client</option>
            </select>
          </Field>
          <Submit>Attach</Submit>
        </ActionForm>
      )}
    </section>
  );
}

/** Pricing profile, agency markup, wallet, credit and earnings (finance and B2B staff). */
async function Commercials({ p }: { p: Partner }) {
  const api = await serverApi();
  const path = { params: { path: { partner_id: p.id } } };
  const [me, { data: funds }, { data: txns }, { data: earnings }, { data: profiles }, { data: markups }] = await Promise.all([
    requireMe(),
    api.GET("/v1/admin/partners/{partner_id}/funds", path),
    api.GET("/v1/admin/partners/{partner_id}/funds/transactions", { params: { path: { partner_id: p.id }, query: { limit: 50 } } }),
    api.GET("/v1/admin/partners/{partner_id}/earnings", path),
    api.GET("/v1/admin/pricing-profiles"),
    api.GET("/v1/admin/partners/{partner_id}/markups", path),
  ]);
  const can = new Set(permissionCodes(me));
  const c = p.currency;
  return (
    <section className="flex flex-col gap-6">
      <h2 className="font-semibold">Commercials</h2>
      {profiles && (
        <div className="flex flex-col gap-2">
          <h3 className="text-sm font-semibold">Pricing profile</h3>
          <ActionForm action={assignProfile} className="flex items-center gap-2">
            <input type="hidden" name="partner_id" value={p.id} />
            <select name="pricing_profile_id" defaultValue={p.settings.pricing_profile_id ?? ""} className={inputClass}
              disabled={!can.has("pricing.manage")} aria-label="Pricing profile">
              <option value="">Platform default B2B pricing</option>
              {profiles.filter((x) => x.status === "active" || x.id === p.settings.pricing_profile_id).map((x) => (
                <option key={x.id} value={x.id}>{x.name}</option>
              ))}
            </select>
            {can.has("pricing.manage") && <Submit tone="plain">Save</Submit>}
            {p.settings.pricing_profile_id && <Link href={`/pricing/${p.settings.pricing_profile_id}`} className="text-sm font-medium text-indigo-600 hover:underline">View rules</Link>}
          </ActionForm>
        </div>
      )}
      {markups && (
        <div>
          <h3 className="mb-1 text-sm font-semibold">Partner&apos;s own markup</h3>
          <RulesTable rules={markups} />
        </div>
      )}
      {funds && <FundsCards s={funds} />}
      {funds && (
        <div className="grid max-w-5xl grid-cols-2 gap-6">
          {can.has("wallet.manage") && (
            <ActionForm action={adjustWallet} className="flex flex-col gap-2 rounded-lg border p-3">
              <h3 className="text-sm font-semibold">Wallet adjustment</h3>
              <input type="hidden" name="partner_id" value={p.id} />
              <input type="hidden" name="action_key" value={newActionKey()} />
              <Field label={`Amount (${c}); negative debits`}><input name="amount" type="number" step="0.01" required className={inputClass} /></Field>
              <Field label="Reason (audited, shown to the partner)"><input name="reason" required minLength={5} className={inputClass} /></Field>
              <div><Submit>Adjust wallet</Submit></div>
            </ActionForm>
          )}
          {can.has("credit.manage") && (
            <ActionForm action={setCredit} className="flex flex-col gap-2 rounded-lg border p-3">
              <h3 className="text-sm font-semibold">Credit facility</h3>
              <input type="hidden" name="partner_id" value={p.id} />
              <Field label={`Limit (${c})`}><input name="credit_limit" type="number" step="0.01" min="0" required defaultValue={funds.credit?.credit_limit ?? "0"} className={inputClass} /></Field>
              <Field label="Status">
                <select name="status" defaultValue={funds.credit?.status ?? "active"} className={inputClass}>
                  <option value="active">active</option><option value="frozen">frozen (no new bookings on credit)</option>
                </select>
              </Field>
              <Field label="Payment terms (days)"><input name="payment_terms_days" type="number" min="0" max="120" defaultValue={funds.credit?.payment_terms_days ?? 30} className={inputClass} /></Field>
              <Field label="Pause credit when an invoice is overdue by more than (days; blank = never)">
                <input name="overdue_grace_days" type="number" min="0" max="90" defaultValue={funds.credit ? (funds.credit.overdue_grace_days ?? "") : 7} className={inputClass} />
              </Field>
              <div><Submit>Save credit</Submit></div>
            </ActionForm>
          )}
          {can.has("credit.manage") && funds.credit && (
            <ActionForm action={settleCredit} className="flex flex-col gap-2 rounded-lg border p-3">
              <h3 className="text-sm font-semibold">Record a settlement</h3>
              <input type="hidden" name="partner_id" value={p.id} />
              <input type="hidden" name="action_key" value={newActionKey()} />
              <Field label={`Amount received (${c})`}><input name="amount" type="number" step="0.01" min="0.01" required className={inputClass} /></Field>
              <Field label="Bank reference"><input name="reference" required minLength={3} className={inputClass} /></Field>
              <Field label="Note"><input name="note" className={inputClass} /></Field>
              <div><Submit>Record settlement</Submit></div>
            </ActionForm>
          )}
          {can.has("wallet.manage") && (
            <ActionForm action={payOutEarnings} className="flex flex-col gap-2 rounded-lg border p-3">
              <h3 className="text-sm font-semibold">Pay earnings</h3>
              <input type="hidden" name="partner_id" value={p.id} />
              <input type="hidden" name="action_key" value={newActionKey()} />
              <p className="text-sm text-slate-600">Moves commission and markup owed into the partner&apos;s wallet; commission on bookings cancelled after an earlier payout is deducted.</p>
              <div><Submit>Pay into wallet</Submit></div>
            </ActionForm>
          )}
        </div>
      )}
      {txns && (
        <div>
          <h3 className="mb-1 text-sm font-semibold">Movements</h3>
          <TransactionsTable rows={txns} bookingHref={(b) => `/bookings/${b}`} />
        </div>
      )}
      {earnings && (
        <div>
          <h3 className="mb-1 text-sm font-semibold">Earnings</h3>
          <EarningsStatement s={earnings} bookingHref={(b) => `/bookings/${b}`} />
        </div>
      )}
    </section>
  );
}
