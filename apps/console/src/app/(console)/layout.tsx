import { visibleNavigation } from "@flyzenia/web-core/navigation";
import Link from "next/link";
import { Suspense } from "react";
import { permissionCodes, requireMe } from "@/lib/session";
import { signOut } from "../login/actions";

export default function ConsoleLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="flex flex-1">
      <aside className="w-60 shrink-0 border-r bg-slate-50 p-4">
        <div className="mb-6 text-lg font-semibold">Flyzenia</div>
        <Suspense fallback={<p className="text-sm text-gray-400">Loading…</p>}>
          <Sidebar />
        </Suspense>
      </aside>
      <main className="flex-1 p-8">{children}</main>
    </div>
  );
}

async function Sidebar() {
  const me = await requireMe();
  const groups = visibleNavigation(permissionCodes(me), {
    isPartnerMember: me.partner != null, partnerType: me.partner?.partner_type ?? null,
    isBrandStaff: me.actor_type === "tenant_admin",
  });
  return (
    <nav className="flex flex-col gap-5 text-sm">
      {groups.map((group) => (
        <div key={group.label}>
          <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-gray-500">{group.label}</div>
          <ul className="flex flex-col gap-1">
            {group.items.map((item) => (
              <li key={item.href}>
                <Link href={item.href} className="block rounded px-2 py-1 hover:bg-slate-200">{item.label}</Link>
              </li>
            ))}
          </ul>
        </div>
      ))}
      <form action={signOut} className="border-t pt-4">
        {me.partner && <div className="mb-1 truncate font-medium">{me.partner.legal_name}</div>}
        <div className="mb-2 truncate text-gray-600">{me.email}</div>
        <button className="text-slate-700 underline">Sign out</button>
      </form>
    </nav>
  );
}
