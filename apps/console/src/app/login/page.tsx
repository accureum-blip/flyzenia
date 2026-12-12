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
        <Suspense fallback={<LoginForm />}>
          <LoginWithNext searchParams={searchParams} />
        </Suspense>
        <p className="border-t pt-5 text-center text-sm text-slate-500">
          Travel business?{" "}
          <Link href="/apply" className="font-medium text-indigo-600 hover:text-indigo-800">Apply to become a partner →</Link>
        </p>
      </div>
    </AuthShell>
  );
}

async function LoginWithNext({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { next } = await searchParams;
  return <LoginForm next={typeof next === "string" ? next : undefined} />;
}

async function Notice({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { error, next } = await searchParams;
  if (next === "/join") {
    return (
      <p className="rounded-lg bg-indigo-50 p-3 text-sm text-indigo-800 ring-1 ring-indigo-200">
        Sign in with your existing Flyzenia email and password to see your invitation.
      </p>
    );
  }
  if (error !== "invitation") return null;
  return (
    <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700 ring-1 ring-red-200">
      That invitation link is invalid or has expired. Ask whoever invited you to send a new one.
    </p>
  );
}
