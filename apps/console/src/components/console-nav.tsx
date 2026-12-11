"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

export interface NavGroupView {
  label: string;
  items: { label: string; href: string }[];
}

const ICON_PATHS: Record<string, ReactNode> = {
  Overview: <path d="M3 12l9-8 9 8M5 10v10h5v-6h4v6h5V10" />,
  "Agent desk": <path d="M2 16l20-6-20-6 4 6-4 6zm4-6h8" />,
  "My company": <path d="M4 21V5a1 1 0 011-1h9a1 1 0 011 1v16M15 9h4a1 1 0 011 1v11M8 8h3M8 12h3M8 16h3M3 21h18" />,
  "My brand": <path d="M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6L12 16.5 6.7 19.4l1.2-6L3.4 9.3l6-.7z" />,
  "Reseller network": <path d="M12 5a2 2 0 100-4 2 2 0 000 4zM5 23a2 2 0 100-4 2 2 0 000 4zm14 0a2 2 0 100-4 2 2 0 000 4zM12 5v6m0 0l-7 8m7-8l7 8" />,
  "Booking Operations": <path d="M4 7h16v12H4zM9 7V4h6v3M4 12h16" />,
  "B2B Management": <path d="M16 11a3 3 0 100-6 3 3 0 000 6zM8 11a3 3 0 100-6 3 3 0 000 6zm-6 9c0-3 3-5 6-5s6 2 6 5m2-5c3 0 6 2 6 5" />,
  "Commercials & Finance": <path d="M12 2v20m5-16H9.5a3.5 3.5 0 000 7h5a3.5 3.5 0 010 7H6" />,
  Corporate: <path d="M3 21h18M5 21V8l7-5 7 5v13M9 21v-5h6v5M9 11h.01M15 11h.01" />,
  Platform: <path d="M12 2l9 5-9 5-9-5 9-5zm-9 10l9 5 9-5M3 17l9 5 9-5" />,
  System: <path d="M12 15a3 3 0 100-6 3 3 0 000 6zm7.4-3a7.4 7.4 0 00-.1-1.3l2-1.6-2-3.4-2.4 1a7.6 7.6 0 00-2.2-1.3L14.4 3h-4l-.4 2.4a7.6 7.6 0 00-2.2 1.3l-2.4-1-2 3.4 2 1.6a7.4 7.4 0 000 2.6l-2 1.6 2 3.4 2.4-1a7.6 7.6 0 002.2 1.3l.4 2.4h4l.4-2.4a7.6 7.6 0 002.2-1.3l2.4 1 2-3.4-2-1.6c.1-.4.1-.9.1-1.3z" />,
};

export function NavIcon({ group, className = "h-4 w-4" }: { group: string; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round"
         strokeLinejoin="round" className={className} aria-hidden>
      {ICON_PATHS[group] ?? <circle cx="12" cy="12" r="4" />}
    </svg>
  );
}

/** The most specific nav entry that matches the current path is the active one. */
function activeHref(pathname: string, groups: NavGroupView[]): string | null {
  let best: string | null = null;
  for (const g of groups) {
    for (const { href } of g.items) {
      const hit = href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
      if (hit && (best === null || href.length > best.length)) best = href;
    }
  }
  return best;
}

export function ConsoleNav({ groups }: { groups: NavGroupView[] }) {
  const pathname = usePathname();
  const active = activeHref(pathname, groups);
  return (
    <nav className="flex flex-col gap-6 text-sm">
      {groups.map((group) => (
        <div key={group.label}>
          <div className="mb-2 flex items-center gap-2 px-2 text-[0.68rem] font-semibold uppercase tracking-[0.12em] text-slate-400">
            <NavIcon group={group.label} className="h-3.5 w-3.5 text-indigo-300" />
            {group.label}
          </div>
          <ul className="flex flex-col gap-0.5">
            {group.items.map((item) => {
              const on = item.href === active;
              return (
                <li key={`${group.label}-${item.href}`}>
                  <Link
                    href={item.href}
                    aria-current={on ? "page" : undefined}
                    className={`group relative flex items-center rounded-lg px-3 py-1.5 transition-colors ${
                      on
                        ? "bg-white/10 font-medium text-white"
                        : "text-slate-300 hover:bg-white/5 hover:text-white"
                    }`}
                  >
                    {on && <span className="absolute inset-y-1.5 left-0 w-0.5 rounded-full bg-gradient-to-b from-indigo-400 to-fuchsia-400" />}
                    {item.label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

/** Page title shown in the top bar, from the active nav entry. */
export function CurrentSection({ groups }: { groups: NavGroupView[] }) {
  const pathname = usePathname();
  const active = activeHref(pathname, groups);
  for (const g of groups) {
    const item = g.items.find((i) => i.href === active);
    if (item) {
      return (
        <div className="flex items-center gap-2 text-sm">
          <span className="text-slate-400">{g.label}</span>
          <span className="text-slate-300">/</span>
          <span className="font-medium text-slate-700">{item.label}</span>
        </div>
      );
    }
  }
  return <span className="text-sm font-medium text-slate-700">Console</span>;
}
