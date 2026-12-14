import { visibleNavigation } from "@flyzenia/web-core/navigation";
import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ConsoleNav, CurrentSection, type NavGroupView } from "@/components/console-nav";
import { permissionCodes, requireMe } from "@/lib/session";
import { signOut } from "../login/actions";

export default function ConsoleLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="flex min-h-screen flex-1">
      <aside className="sticky top-0 flex h-screen w-64 shrink-0 flex-col bg-[radial-gradient(120%_60%_at_0%_0%,#312e81_0%,#0f172a_55%)] text-slate-200">
        <Link href="/" className="flex items-center gap-2.5 px-5 pb-5 pt-6">
          <Suspense fallback={<PlatformMark />}>
            <BrandMark />
          </Suspense>
        </Link>
        <div className="flex-1 overflow-y-auto px-3 pb-4 [scrollbar-color:rgb(255_255_255/0.15)_transparent] [scrollbar-width:thin]">
          <Suspense fallback={<NavSkeleton />}>
            <Sidebar />
          </Suspense>
        </div>
        <Suspense>
          <UserCard />
        </Suspense>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-10 flex h-14 items-center justify-between border-b border-slate-200/70 bg-white/75 px-8 backdrop-blur">
          <Suspense fallback={<span />}>
            <TopBar />
          </Suspense>
          <Suspense>
            <TenantChip />
          </Suspense>
        </header>
        <main className="flex-1 p-6 lg:p-8">
          <div className="card animate-fade-up min-h-full p-6 lg:p-8">{children}</div>
        </main>
      </div>
    </div>
  );
}

function PlatformMark() {
  return (
    <>
      <Logo />
      <span className="flex flex-col leading-tight">
        <span className="text-[1.05rem] font-semibold tracking-tight text-white">Flyzenia</span>
        <span className="text-[0.68rem] uppercase tracking-[0.14em] text-indigo-300">Console</span>
      </span>
    </>
  );
}

/** Partner members see the brand their customers see (their own or their distributor's), if there is one. */
async function BrandMark() {
  const me = await requireMe();
  if (!me.partner) return <PlatformMark />;
  const api = await serverApi();
  const { data: b } = await api.GET("/v1/partner/branding");
  if (!b || b.shown.source === "platform") return <PlatformMark />;
  return (
    <>
      {b.shown.logo_url ? (
        // eslint-disable-next-line @next/next/no-img-element -- logo from the storage host
        <img src={b.shown.logo_url} alt="" className="h-9 max-w-20 rounded-lg bg-white object-contain p-1" />
      ) : (
        <span className="grid h-9 w-9 place-items-center rounded-xl font-semibold text-white" style={{ background: b.shown.primary_color }}>
          {b.shown.name.slice(0, 1).toUpperCase()}
        </span>
      )}
      <span className="flex min-w-0 flex-col leading-tight">
        <span className="truncate text-[1.05rem] font-semibold tracking-tight text-white">{b.shown.name}</span>
        <span className="text-[0.68rem] uppercase tracking-[0.14em] text-indigo-300">Partner portal</span>
      </span>
    </>
  );
}

function Logo() {
  return (
    <span className="grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-br from-indigo-400 via-violet-500 to-fuchsia-500 shadow-lg shadow-indigo-900/40">
      <svg viewBox="0 0 24 24" className="h-5 w-5 text-white" fill="currentColor" aria-hidden>
        <path d="M21 15.5v-2l-8-5V3.5a1.5 1.5 0 00-3 0V8.5l-8 5v2l8-2.5V18l-2 1.5V21l3.5-1 3.5 1v-1.5L13 18v-5z" />
      </svg>
    </span>
  );
}

function NavSkeleton() {
  return (
    <div className="flex flex-col gap-2 px-2">
      {Array.from({ length: 8 }, (_, i) => <div key={i} className="h-6 animate-pulse rounded-lg bg-white/5" />)}
    </div>
  );
}

async function navGroups(): Promise<NavGroupView[]> {
  const me = await requireMe();
  return visibleNavigation(permissionCodes(me), {
    isPartnerMember: me.partner != null, partnerType: me.partner?.partner_type ?? null,
    isBrandStaff: me.actor_type === "tenant_admin",
  }).map((g) => ({ label: g.label, items: g.items.map((i) => ({ label: i.label, href: i.href })) }));
}

async function Sidebar() {
  return <ConsoleNav groups={await navGroups()} />;
}

async function TopBar() {
  return <CurrentSection groups={await navGroups()} />;
}

async function TenantChip() {
  const me = await requireMe();
  return (
    <span className="flex items-center gap-2">
      {!me.mfa_verified && (
        <Link href="/account/security" className="chip bg-amber-50 text-amber-700 ring-1 ring-amber-200 hover:bg-amber-100">
          MFA not verified
        </Link>
      )}
      <span className="chip bg-indigo-50 text-indigo-700 ring-1 ring-indigo-200">
        <span className="h-1.5 w-1.5 rounded-full bg-indigo-500" />
        {me.tenant_code} · {me.actor_type.replaceAll("_", " ")}
      </span>
    </span>
  );
}

async function UserCard() {
  const me = await requireMe();
  const name = me.full_name ?? me.email ?? "User";
  const initials = name.split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((s) => s[0]?.toUpperCase()).join("");
  return (
    <form action={signOut} className="m-3 flex items-center gap-3 rounded-xl bg-white/5 p-3 ring-1 ring-white/10">
      <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-gradient-to-br from-indigo-500 to-fuchsia-500 text-xs font-semibold text-white">
        {initials}
      </span>
      <span className="flex min-w-0 flex-1 flex-col text-xs">
        <span className="truncate font-medium text-white">{me.partner?.legal_name ?? name}</span>
        <span className="truncate text-slate-400">{me.email}</span>
      </span>
      <button title="Sign out" aria-label="Sign out"
              className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-white/10 hover:text-white">
        <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" aria-hidden>
          <path d="M15 4h3a2 2 0 012 2v12a2 2 0 01-2 2h-3M10 17l5-5-5-5M15 12H3" />
        </svg>
      </button>
    </form>
  );
}
