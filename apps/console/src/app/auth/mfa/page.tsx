import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { verifyMfa } from "./actions";

export default function MfaPage({ searchParams }: PageProps<"/auth/mfa">) {
  return (
    <main className="flex flex-1 items-center justify-center p-8">
      <div className="flex w-80 flex-col gap-4">
        <h1 className="text-xl font-semibold">Two-factor authentication</h1>
        <p className="text-sm text-gray-600">Enter the 6-digit code from your authenticator app.</p>
        <ActionForm action={verifyMfa} className="flex flex-col gap-3">
          <Suspense><Next searchParams={searchParams} /></Suspense>
          <Field label="Code">
            <input name="code" required inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]{6,7}" autoFocus className={inputClass} />
          </Field>
          <Submit>Verify</Submit>
        </ActionForm>
      </div>
    </main>
  );
}

async function Next({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const next = (await searchParams).next;
  return <input type="hidden" name="next" value={typeof next === "string" ? next : "/"} />;
}
