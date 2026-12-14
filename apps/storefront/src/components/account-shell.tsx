import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";

const NAV: { href: string; label: string; icon: string; members?: boolean }[] = [
  { href: "/account", label: "Overview", icon: "M3 12l9-8 9 8M5 10v10h14V10" },
  { href: "/trips", label: "My trips", icon: "M21 15.5v-2l-8-5V3.5a1.5 1.5 0 00-3 0V8.5l-8 5v2l8-2.5V18l-2 1.5V21l3.5-1 3.5 1v-1.5L13 18v-5z" },
  { href: "/account/documents", label: "Tickets & receipts", icon: "M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6" },
  { href: "/travellers", label: "Travellers", icon: "M16 20v-1a4 4 0 00-8 0v1M12 11a3 3 0 100-6 3 3 0 000 6z", members: true },
  { href: "/account/requests", label: "Help requests", icon: "M4 5h16v11H8l-4 4z" },
  { href: "/account/profile", label: "Profile & security", icon: "M12 15a3 3 0 100-6 3 3 0 000 6zM19 12a7 7 0 01-.1 1.2l2 1.6-2 3.4-2.4-1a7 7 0 01-2 1.2L14 21h-4l-.5-2.6a7 7 0 01-2-1.2l-2.4 1-2-3.4 2-1.6A7 7 0 015 12", members: true },
];

/** The signed-in customer's area: sidebar with their name and sections, content on the right. */
export async function AccountShell({ active, next, children }: { active: string; next: string; children: ReactNode }) {
  const api = await serverApi({ storefront: true });
  const { data: me } = await api.GET("/v1/me");
  if (!me) redirect(`/login?next=${encodeURIComponent(next)}`);
  const name = me.is_guest ? "Guest" : (me.full_name ?? me.email ?? "Traveller");
  return (
    <div className="grid gap-8 lg:grid-cols-[15rem_1fr] print:block">
      <aside className="flex flex-col gap-4 print:hidden lg:sticky lg:top-24 lg:self-start">
        <div className="flex items-center gap-3 rounded-2xl bg-white p-4 shadow-sm">
          <span className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-brand text-lg font-semibold uppercase text-white">{name.slice(0, 1)}</span>
          <span className="min-w-0">
            <span className="block truncate font-semibold text-slate-900">{name}</span>
            <span className="block truncate text-xs text-slate-500">{me.is_guest ? "Guest booking" : me.email}</span>
          </span>
        </div>
        <nav className="flex gap-1 overflow-x-auto rounded-2xl bg-white p-2 shadow-sm lg:flex-col">
          {NAV.filter((n) => !(n.members && me.is_guest)).map((n) => {
            const on = n.href === active;
            return (
              <Link key={n.href} href={n.href}
                    className={`flex shrink-0 items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium transition ${on ? "bg-brand text-white" : "text-slate-600 hover:bg-brand-soft hover:text-brand"}`}>
                <svg viewBox="0 0 24 24" className="h-[18px] w-[18px]" fill={n.href === "/trips" ? "currentColor" : "none"}
                     stroke={n.href === "/trips" ? "none" : "currentColor"} strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                  <path d={n.icon} />
                </svg>
                {n.label}
              </Link>
            );
          })}
        </nav>
        {me.is_guest && (
          <Link href="/account" className="rounded-2xl border border-brand/30 bg-brand-soft p-4 text-sm text-slate-700">
            <strong className="text-brand">Create an account</strong> to keep your bookings and save travellers.
          </Link>
        )}
      </aside>
      <div className="flex min-w-0 flex-col gap-6">{children}</div>
    </div>
  );
}

export function PageTitle({ title, text, children }: { title: string; text?: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-3xl font-semibold text-slate-900">{title}</h1>
        {text && <p className="mt-1 text-slate-500">{text}</p>}
      </div>
      {children}
    </div>
  );
}
