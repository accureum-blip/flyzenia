import Link from "next/link";

export const ACTOR: Record<string, string> = {
  platform_staff: "Staff",
  partner_user: "Partner users",
  corporate_user: "Corporate users",
  tenant_admin: "Brand admins",
  customer: "Customers",
};

export const SCOPE: Record<string, string> = {
  platform: "Platform", tenant: "Brand", partner: "Partner", branch: "Branch", team: "Team",
};

const TONE: Record<string, string> = {
  active: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  invited: "bg-sky-50 text-sky-700 ring-sky-200",
  suspended: "bg-amber-50 text-amber-800 ring-amber-200",
  closed: "bg-slate-100 text-slate-500 ring-slate-200",
  pending: "bg-slate-100 text-slate-500 ring-slate-200",
};

export function AccountStatus({ status }: { status: string }) {
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${TONE[status] ?? TONE.pending}`}>{status}</span>;
}

export function RoleChip({ name, scope }: { name: string; scope?: string }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-md bg-indigo-50 px-1.5 py-0.5 text-[11px] font-medium text-indigo-700 ring-1 ring-indigo-200">
      {name}{scope && scope !== "Platform" && <span className="font-normal text-indigo-500">· {scope}</span>}
    </span>
  );
}

export function UsersTabs({ active }: { active: "directory" | "roles" }) {
  const tab = (href: string, label: string, on: boolean) => (
    <Link href={href} className={`border-b-2 px-1 pb-2 text-sm font-medium ${on ? "border-indigo-600 text-indigo-700" : "border-transparent text-slate-500 hover:text-slate-800"}`}>{label}</Link>
  );
  return (
    <div className="flex gap-6 border-b">
      {tab("/users", "Directory", active === "directory")}
      {tab("/users/roles", "Roles & permissions", active === "roles")}
    </div>
  );
}
