import { CURRENCY_COOKIE, serverApi } from "@flyzenia/web-core/server";
import { cookies } from "next/headers";
import Link from "next/link";
import { Suspense } from "react";
import { setCurrency } from "@/app/currency/actions";
import { signOut } from "@/app/login/actions";
import { currentTenant } from "@/lib/tenant";

export function SiteHeader() {
  return (
    <header className="sticky top-0 z-30 print:hidden border-b border-[var(--header-border)] bg-[var(--header-bg)] text-[var(--header-fg)] backdrop-blur-md">
     <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-6">
      <Link href="/" className="rounded-lg">
        <Suspense fallback={<span className="text-xl font-semibold">…</span>}>
          <Brand />
        </Suspense>
      </Link>
      <div className="flex items-center gap-3 sm:gap-5">
        <Suspense><CurrencySwitcher /></Suspense>
        <Suspense fallback={<span className="text-sm text-slate-500">…</span>}>
          <Account />
        </Suspense>
      </div>
     </div>
    </header>
  );
}

async function Brand() {
  const tenant = await currentTenant();
  if (!tenant) return <span className="text-xl font-semibold">Unknown storefront</span>;
  const b = tenant.branding;
  return (
    <span className="flex items-center gap-2.5">
      {b.logo_url ? (
        // eslint-disable-next-line @next/next/no-img-element -- logo from the storage host
        <img src={b.logo_url} alt="" className="h-9 w-auto" />
      ) : (
        <span className="grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-br from-brand to-brand-deep text-white shadow-md shadow-slate-300">
          <svg viewBox="0 0 24 24" className="h-5 w-5 -rotate-45" fill="currentColor" aria-hidden>
            <path d="M21 15.5v-2l-8-5V3.5a1.5 1.5 0 00-3 0V8.5l-8 5v2l8-2.5V18l-2 1.5V21l3.5-1 3.5 1v-1.5L13 18v-5z" />
          </svg>
        </span>
      )}
      <span className="text-xl font-semibold tracking-tight">{b.display_name}</span>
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
    <form action={setCurrency} className="flex items-center gap-1 rounded-full border bg-white p-1 text-sm text-slate-900">
      <select name="currency" defaultValue={current} aria-label="Currency" className="rounded-full !border-0 bg-transparent py-0.5 pl-2 pr-1 font-medium">
        {tenant.currencies.map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
      <button className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700 hover:bg-slate-200">Change</button>
    </form>
  );
}

async function Account() {
  const api = await serverApi({ storefront: true });
  const { data: me } = await api.GET("/v1/me");
  if (!me) {
    return (
      <Link href="/login" className="rounded-full bg-[var(--header-cta)] px-4 py-1.5 text-sm font-medium text-white">
        Sign in
      </Link>
    );
  }
  const name = me.is_guest ? "Guest" : (me.full_name ?? me.email ?? "Account");
  return (
    <form action={signOut} className="flex items-center gap-2 text-sm sm:gap-3">
      <Link href="/trips" className="rounded-full px-3 py-1.5 font-medium text-[var(--header-muted)] hover:bg-brand-soft hover:text-brand">
        My trips
      </Link>
      {me.is_guest ? (
        <Link href="/account" className="rounded-full px-3 py-1.5 font-medium text-[var(--header-fg)] underline-offset-4 hover:bg-brand-soft hover:text-brand">
          Create account
        </Link>
      ) : (
        <Link href="/travellers" className="hidden rounded-full px-3 py-1.5 font-medium text-[var(--header-muted)] hover:bg-brand-soft hover:text-brand sm:inline">
          Travellers
        </Link>
      )}
      <Link href="/account" className="hidden items-center gap-2 rounded-full pr-2 hover:bg-brand-soft sm:flex" title="My account">
        <span className="grid h-8 w-8 place-items-center rounded-full bg-brand-soft text-xs font-semibold uppercase text-brand">
          {name.slice(0, 1)}
        </span>
        <span className="max-w-40 truncate text-[var(--header-muted)]">{name}</span>
      </Link>
      <button className="rounded-full border border-current/25 px-3 py-1.5 text-[var(--header-muted)] hover:bg-slate-50 hover:text-slate-700">Sign out</button>
    </form>
  );
}
