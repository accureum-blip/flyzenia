import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { currentTenant } from "@/lib/tenant";
import { signOut } from "./login/actions";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-10 p-8">
      <header className="flex items-center justify-between">
        <Suspense fallback={<span className="text-xl font-semibold">…</span>}>
          <Brand />
        </Suspense>
        <Suspense fallback={<span className="text-sm text-gray-500">…</span>}>
          <Account />
        </Suspense>
      </header>

      <section className="rounded-xl border p-8">
        <h1 className="text-3xl font-semibold">Where to next?</h1>
        <p className="mt-2 text-gray-600">Flight search arrives in Phase 1.</p>
      </section>
    </main>
  );
}

async function Brand() {
  const tenant = await currentTenant();
  return (
    <span className="text-xl font-semibold">
      {tenant?.name ?? "Unknown storefront"}
      {tenant && <span className="ml-2 text-xs font-normal text-gray-500">{tenant.default_currency}</span>}
    </span>
  );
}

async function Account() {
  const api = await serverApi();
  const { data: me } = await api.GET("/v1/me");
  if (!me) {
    return <Link href="/login" className="text-sm font-medium text-sky-700">Sign in</Link>;
  }
  return (
    <form action={signOut} className="flex items-center gap-3 text-sm">
      <span>{me.full_name ?? me.email}</span>
      <button className="text-sky-700 underline">Sign out</button>
    </form>
  );
}
