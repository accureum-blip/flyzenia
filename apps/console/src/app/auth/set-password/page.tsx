import { AuthShell } from "@/components/auth-shell";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { setPassword } from "./actions";

export default function SetPasswordPage() {
  return (
    <AuthShell>
      <div className="flex flex-col gap-4">
        <h1 className="text-3xl font-semibold">Choose your password</h1>
        <p className="-mt-2 mb-2 text-sm text-slate-500">At least 10 characters, with letters and numbers.</p>
        <ActionForm action={setPassword} className="flex flex-col gap-3">
          <Field label="Password"><input name="password" type="password" required minLength={10} autoComplete="new-password" className={inputClass} /></Field>
          <Field label="Confirm password"><input name="confirm" type="password" required minLength={10} autoComplete="new-password" className={inputClass} /></Field>
          <Submit>Continue</Submit>
        </ActionForm>
      </div>
    </AuthShell>
  );
}
