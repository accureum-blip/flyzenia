import { CURRENCY_COOKIE, serverApi } from "@flyzenia/web-core/server";
import { cookies } from "next/headers";
import Link from "next/link";
import { Suspense } from "react";
import { setCurrency } from "@/app/currency/actions";
import { signOut } from "@/app/login/actions";
import { currentTenant } from "@/lib/tenant";

export function SiteHeader() {
  return (
    <header className="flex items-center justify-between gap-4 border-b bg-white px-8 py-4">
      <Link href="/">
        <Suspense fallback={<span className="text-xl font-semibold">…</span>}>
          <Brand />
        </Suspense>
      </Link>
      <div className="flex items-center gap-6">
        <Suspense><CurrencySwitcher /></Suspense>
        <Suspense fallback={<span className="text-sm text-gray-500">…</span>}>
          <Account />
        </Suspense>
      </div>
    </header>
  );
}

async function Brand() {
  const tenant = await currentTenant();
  if (!tenant) return <span className="text-xl font-semibold">Unknown storefront</span>;
  const b = tenant.branding;
  return (
    <span className="flex items-center gap-3">
      {/* eslint-disable-next-line @next/next/no-img-element -- logo from the storage host */}
      {b.logo_url && <img src={b.logo_url} alt="" className="h-8 w-auto" />}
      <span className="text-xl font-semibold text-brand">{b.display_name}</span>
    </span>
  );
}

/** Shown when the brand sells in more than one currency. Works without JavaScript. */
async function CurrencySwitcher() {
  const tenant = await currentTenant();
  if (!tenant || tenant.currencies.length < 2) return null;
  const chosen = (await cookies()).get(CURRENCY_COOKIE)?.value;
  const current = chosen && tenant.currencies.includes(chosen) ? chosen : tenant.default_currency;
  return (
    <form action={setCurrency} className="flex items-center gap-1 text-sm">
      <select name="currency" defaultValue={current} aria-label="Currency" className="rounded border px-2 py-1">
        {tenant.currencies.map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
      <button className="text-brand underline">Change</button>
    </form>
  );
}

async function Account() {
  const api = await serverApi({ storefront: true });
  const { data: me } = await api.GET("/v1/me");
  if (!me) return <Link href="/login" className="text-sm font-medium text-brand">Sign in</Link>;
  return (
    <form action={signOut} className="flex items-center gap-4 text-sm">
      <Link href="/trips" className="font-medium text-brand">My trips</Link>
      <span>{me.full_name ?? me.email}</span>
      <button className="text-brand underline">Sign out</button>
    </form>
  );
}
