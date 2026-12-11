import { Suspense } from "react";
import { AuthShell } from "@/components/auth-shell";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { verifyMfa } from "./actions";

export default function MfaPage({ searchParams }: PageProps<"/auth/mfa">) {
  return (
    <AuthShell>
      <div className="flex flex-col gap-4">
        <h1 className="text-3xl font-semibold">Two-factor authentication</h1>
        <p className="-mt-2 mb-2 text-sm text-slate-500">Enter the 6-digit code from your authenticator app.</p>
        <ActionForm action={verifyMfa} className="flex flex-col gap-3">
          <Suspense><Next searchParams={searchParams} /></Suspense>
          <Field label="Code">
            <input name="code" required inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]{6,7}" autoFocus className={inputClass} />
          </Field>
          <Submit>Verify</Submit>
        </ActionForm>
      </div>
    </AuthShell>
  );
}

async function Next({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const next = (await searchParams).next;
  return <input type="hidden" name="next" value={typeof next === "string" ? next : "/"} />;
}
