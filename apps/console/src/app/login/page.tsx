import Link from "next/link";
import { Suspense } from "react";
import { LoginForm } from "./login-form";

export default function LoginPage({ searchParams }: PageProps<"/login">) {
  return (
    <main className="flex flex-1 flex-col items-center justify-center gap-4 p-8">
      <Suspense>
        <Notice searchParams={searchParams} />
      </Suspense>
      <LoginForm />
      <p className="text-sm text-gray-600">
        Travel business? <Link href="/apply" className="text-sky-700 underline">Apply to become a partner</Link>
      </p>
    </main>
  );
}

async function Notice({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { error } = await searchParams;
  if (error !== "invitation") return null;
  return (
    <p role="alert" className="max-w-sm text-center text-sm text-red-700">
      That invitation link is invalid or has expired. Ask whoever invited you to send a new one.
    </p>
  );
}
