import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { setPassword } from "./actions";

export default function SetPasswordPage() {
  return (
    <main className="flex flex-1 items-center justify-center p-8">
      <div className="flex w-80 flex-col gap-4">
        <h1 className="text-xl font-semibold">Choose your password</h1>
        <p className="text-sm text-gray-600">At least 10 characters, with letters and numbers.</p>
        <ActionForm action={setPassword} className="flex flex-col gap-3">
          <Field label="Password"><input name="password" type="password" required minLength={10} autoComplete="new-password" className={inputClass} /></Field>
          <Field label="Confirm password"><input name="confirm" type="password" required minLength={10} autoComplete="new-password" className={inputClass} /></Field>
          <Submit>Continue</Submit>
        </ActionForm>
      </div>
    </main>
  );
}
