import { createSupabaseServerClient } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Submit } from "@/components/action-form";
import { requireMe } from "@/lib/session";
import { removeFactor } from "./actions";
import { EnrolForm } from "./enrol-form";

export default function SecurityPage() {
  return (
    <div className="flex max-w-2xl flex-col gap-6">
      <h1 className="text-2xl font-semibold">Account security</h1>
      <Suspense fallback={<p className="text-sm text-slate-400">Loading…</p>}><Factors /></Suspense>
    </div>
  );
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
    <section className="flex flex-col gap-4 text-sm">
      <p>
        Two-factor authentication asks for a code from an authenticator app when you sign in.
        {required && <strong> {me.partner?.legal_name} requires it for the agent desk.</strong>}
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
    </section>
  );
}
