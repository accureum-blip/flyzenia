import Link from "next/link";
import { Suspense } from "react";
import { AuthShell } from "@/components/auth-shell";
import { LoginForm } from "./login-form";

export default function LoginPage({ searchParams }: PageProps<"/login">) {
  return (
    <AuthShell>
      <div className="flex flex-col gap-6">
        <Suspense>
          <Notice searchParams={searchParams} />
        </Suspense>
        <LoginForm />
        <p className="border-t pt-5 text-center text-sm text-slate-500">
          Travel business?{" "}
          <Link href="/apply" className="font-medium text-indigo-600 hover:text-indigo-800">Apply to become a partner →</Link>
        </p>
      </div>
    </AuthShell>
  );
}

async function Notice({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { error } = await searchParams;
  if (error !== "invitation") return null;
  return (
    <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700 ring-1 ring-red-200">
      That invitation link is invalid or has expired. Ask whoever invited you to send a new one.
    </p>
  );
}
