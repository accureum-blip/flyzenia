import { createSupabaseServerClient, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense, type ReactNode } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { requireMe } from "@/lib/session";
import { changePassword, removeFactor, signOutOthers, updateProfile } from "./actions";
import { EnrolForm } from "./enrol-form";

const SCOPE: Record<string, string> = { platform: "Platform", tenant: "Brand", partner: "Partner", branch: "Branch", team: "Team" };
const card = "rounded-xl border bg-white p-5 shadow-xs";

export default function SecurityPage() {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Account &amp; security</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">Your profile, password, two-factor sign-in and sessions, and what your roles allow you to do.</p>
      </div>
      <Suspense fallback={<p className="text-sm text-slate-400">Loading…</p>}><Account /></Suspense>
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (<><dt className="text-slate-500">{label}</dt><dd>{children}</dd></>);
}

async function Account() {
  const api = await serverApi();
  const { data: a } = await api.GET("/v1/me/account");
  if (!a) return <p className="text-sm text-red-600">Could not load your account.</p>;

  return (
    <div className="flex flex-col gap-6 text-sm">
      <div className="grid gap-6 lg:grid-cols-2">
        <section className={card}>
          <h2 className="mb-3 font-semibold">Profile</h2>
          <dl className="mb-4 grid grid-cols-[9rem_1fr] gap-y-1.5">
            <Row label="Email">{a.email ?? "—"}</Row>
            <Row label="Organisation">{a.partner_name ?? a.tenant_name}</Row>
            <Row label="Account since">{when(a.created_at)}</Row>
          </dl>
          <ActionForm action={updateProfile} className="flex flex-col gap-3">
            <div className="grid grid-cols-2 gap-3">
              <Field label="Name"><input name="full_name" required minLength={2} maxLength={120} defaultValue={a.full_name ?? ""} className={inputClass} /></Field>
              <Field label="Phone"><input name="phone" type="tel" maxLength={30} defaultValue={a.phone ?? ""} placeholder="+44 20 7946 0000" className={inputClass} /></Field>
            </div>
            <p className="text-xs text-slate-500">To change your email address, ask an administrator.</p>
            <div><Submit>Save profile</Submit></div>
          </ActionForm>
        </section>

        <section className={card}>
          <h2 className="font-semibold">Password</h2>
          <p className="mb-3 text-xs text-slate-500">
            {a.password_changed_at ? <>Last changed {when(a.password_changed_at)}.</> : "Never changed from this page."} At least 10 characters, with letters and digits.
          </p>
          <ActionForm action={changePassword} className="flex flex-col gap-3">
            <Field label="Current password"><input name="current_password" type="password" required autoComplete="current-password" className={inputClass} /></Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="New password"><input name="new_password" type="password" required minLength={10} autoComplete="new-password" className={inputClass} /></Field>
              <Field label="Repeat new password"><input name="confirm_password" type="password" required minLength={10} autoComplete="new-password" className={inputClass} /></Field>
            </div>
            <p className="text-xs text-slate-500">We email you when your password changes. Other devices stay signed in until you sign them out below.</p>
            <div><Submit>Change password</Submit></div>
          </ActionForm>
        </section>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className={card}>
          <h2 className="mb-3 font-semibold">Two-factor sign-in</h2>
          <Suspense fallback={<p className="text-slate-400">Loading…</p>}><Factors /></Suspense>
        </section>

        <section className={card}>
          <h2 className="mb-3 font-semibold">Sessions</h2>
          <dl className="mb-4 grid grid-cols-[9rem_1fr] gap-y-1.5">
            <Row label="Last sign-in">{a.last_sign_in_at ? when(a.last_sign_in_at) : "—"}</Row>
            <Suspense fallback={null}><SessionLevel /></Suspense>
          </dl>
          <ActionForm action={signOutOthers} className="flex flex-col items-start gap-2">
            <Submit tone="plain">Sign out of all other devices</Submit>
            <p className="text-xs text-slate-500">Use this after changing your password or if you signed in on a shared computer. This session stays signed in.</p>
          </ActionForm>
        </section>
      </div>

      <section className={card}>
        <h2 className="font-semibold">Your access</h2>
        <p className="mb-3 text-xs text-slate-500">Roles are granted by your administrator. Each applies at the scope shown.</p>
        {!a.roles.length ? <p className="text-slate-500">You have no roles: you can manage your own bookings and profile.</p> : (
          <div className="flex flex-col divide-y">
            {a.roles.map((r) => (
              <details key={`${r.role_name}${r.scope_label}`} className="py-2">
                <summary className="flex cursor-pointer flex-wrap items-baseline gap-x-3">
                  <span className="font-medium">{r.role_name}</span>
                  <span className="text-slate-500">{SCOPE[r.scope_type] ?? r.scope_type}{r.scope_type !== "platform" && <> · {r.scope_label}</>}</span>
                  <span className="text-xs text-slate-400">since {when(r.granted_at)}{r.expires_at && <> · expires {when(r.expires_at)}</>} · {r.permissions.length} permissions</span>
                </summary>
                <div className="mt-2 flex flex-wrap gap-1">
                  {r.permissions.map((p) => <span key={p} className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-700">{p}</span>)}
                </div>
              </details>
            ))}
          </div>
        )}
      </section>

      <section className={card}>
        <h2 className="mb-3 font-semibold">Your recent changes</h2>
        {!a.recent_changes.length ? <p className="text-slate-500">Nothing yet.</p> : (
          <ul className="flex flex-col gap-1.5">
            {a.recent_changes.map((c, i) => (
              <li key={i} className="flex flex-wrap gap-3">
                <span className="w-40 shrink-0 text-slate-500">{when(c.occurred_at)}</span>
                <span className="font-mono text-xs">{c.action}</span>
                <span className="text-slate-500">{c.resource_type.replaceAll("_", " ")}</span>
                {c.ip_address && <span className="text-xs text-slate-400">from {c.ip_address}</span>}
              </li>
            ))}
          </ul>
        )}
        <p className="mt-3 text-xs text-slate-500">Something you don&apos;t recognise? Change your password, sign out other devices and tell your administrator.</p>
      </section>
    </div>
  );
}

async function SessionLevel() {
  const supabase = await createSupabaseServerClient();
  const { data: aal } = await supabase.auth.mfa.getAuthenticatorAssuranceLevel();
  return <Row label="This session">{aal?.currentLevel === "aal2" ? "Verified with a two-factor code" : "Password only"}</Row>;
}

async function Factors() {
  const me = await requireMe();
  const supabase = await createSupabaseServerClient();
  const [{ data: factors }, { data: aal }] = await Promise.all([
    supabase.auth.mfa.listFactors(), supabase.auth.mfa.getAuthenticatorAssuranceLevel(),
  ]);
  const verified = factors?.totp ?? [];
  const required = me.partner?.require_mfa === true;
  return (
    <div className="flex flex-col gap-4">
      <p>
        <span className={`mr-2 rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${verified.length ? "bg-emerald-50 text-emerald-700 ring-emerald-200" : "bg-amber-50 text-amber-800 ring-amber-200"}`}>{verified.length ? "On" : "Off"}</span>
        An authenticator app asks for a code each time you sign in.
        {me.partner?.require_mfa && <strong> {me.partner.legal_name} requires it for the agent desk.</strong>}
        {me.actor_type === "platform_staff" && <strong> Staff accounts should always use it.</strong>}
      </p>
      {verified.length > 0 && aal?.currentLevel !== "aal2" && (
        <p className="rounded-lg border border-amber-300 bg-amber-50 p-3">
          This session was not verified with a code. <Link href="/auth/mfa?next=/account/security" className="font-medium text-indigo-600 hover:underline">Enter a code now</Link>.
        </p>
      )}
      {verified.map((f) => (
        <ActionForm key={f.id} action={removeFactor} className="flex items-center gap-4 border-t py-2">
          <input type="hidden" name="factor_id" value={f.id} />
          <span className="flex-1">{f.friendly_name ?? "Authenticator app"} · added {f.created_at.slice(0, 10)}</span>
          {!required && <Submit tone="plain">Remove</Submit>}
        </ActionForm>
      ))}
      {verified.length === 0 && <EnrolForm />}
    </div>
  );
}
