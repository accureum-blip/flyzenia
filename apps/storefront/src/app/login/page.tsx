import Link from "next/link";
import { LoginForm } from "./login-form";

export default function LoginPage() {
  return (
    <main className="flex flex-1 flex-col items-center justify-center gap-6 p-8">
      <Link href="/" className="text-sm text-sky-700">← Back</Link>
      <LoginForm />
    </main>
  );
}
