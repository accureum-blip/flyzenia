import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { signOut } from "@/app/login/actions";
import { currentTenant } from "@/lib/tenant";

export function SiteHeader() {
  return (
    <header className="flex items-center justify-between border-b px-8 py-4">
      <Link href="/">
        <Suspense fallback={<span className="text-xl font-semibold">…</span>}>
          <Brand />
        </Suspense>
      </Link>
      <Suspense fallback={<span className="text-sm text-gray-500">…</span>}>
        <Account />
      </Suspense>
    </header>
  );
}

async function Brand() {
  const tenant = await currentTenant();
  return <span className="text-xl font-semibold">{tenant?.name ?? "Unknown storefront"}</span>;
}

async function Account() {
  const api = await serverApi({ storefront: true });
  const { data: me } = await api.GET("/v1/me");
  if (!me) return <Link href="/login" className="text-sm font-medium text-sky-700">Sign in</Link>;
  return (
    <form action={signOut} className="flex items-center gap-4 text-sm">
      <Link href="/trips" className="font-medium text-sky-700">My trips</Link>
      <span>{me.full_name ?? me.email}</span>
      <button className="text-sky-700 underline">Sign out</button>
    </form>
  );
}
