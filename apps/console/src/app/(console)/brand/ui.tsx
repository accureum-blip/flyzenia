import type { Schemas } from "@flyzenia/web-core/server";
import Link from "next/link";
import { requireMe } from "@/lib/session";
import { one, type Query } from "../desk/ui";

/** Brand pages serve the brand's own staff (their tenant) and platform staff (?tenant=<id>). */
export async function brandContext(q: Query): Promise<{ tenantId: string; suffix: string }> {
  const me = await requireMe();
  const requested = one(q, "tenant");
  const tenantId = requested ?? me.tenant_id;
  return { tenantId, suffix: requested ? `?tenant=${requested}` : "" };
}

const TABS: [string, string][] = [
  ["/brand", "Brand & settings"], ["/brand/themes", "Theme"], ["/brand/domains", "Domains"], ["/brand/pricing", "Markup & fees"],
  ["/brand/suppliers", "Suppliers"],
  ["/brand/users", "Users"], ["/brand/reports", "Sales"], ["/brand/marketing", "Marketing"], ["/brand/earnings", "Earnings"],
  ["/brand/billing", "Billing"],
];

export function BrandHeader({ brand, suffix, active }: { brand: Schemas["TenantDetail"]; suffix: string; active: string }) {
  return (
    <header className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline gap-3">
        <h1 className="text-2xl font-semibold">{brand.name}</h1>
        <StatusPill status={brand.status} />
        {brand.storefront_url && (
          <a href={brand.storefront_url} target="_blank" rel="noreferrer" className="text-sm text-indigo-600 hover:underline">
            {brand.storefront_url.replace(/^https?:\/\//, "")} ↗
          </a>
        )}
        {brand.crm_url && (
          <span className="text-sm text-slate-500">
            CRM: <span className="font-mono">{brand.crm_url.replace(/^https?:\/\//, "")}</span>
          </span>
        )}
        {suffix && <Link href={`/tenants/${brand.id}`} className="text-sm text-slate-500 hover:underline">staff view</Link>}
      </div>
      <nav className="flex flex-wrap gap-4 border-b text-sm">
        {TABS.map(([href, label]) => (
          <Link key={href} href={`${href}${suffix}`}
            className={`-mb-px border-b-2 pb-2 ${active === href ? "border-slate-900 font-medium" : "border-transparent text-slate-600"}`}>
            {label}
          </Link>
        ))}
      </nav>
    </header>
  );
}

export function StatusPill({ status }: { status: string }) {
  const tone = status === "active" ? "bg-green-100 text-green-800" : status === "suspended" ? "bg-red-100 text-red-800"
    : "bg-amber-100 text-amber-800";
  return <span className={`rounded-lg px-1.5 py-0.5 text-xs ${tone}`}>{status}</span>;
}

export function Refused({ error }: { error: unknown }) {
  const p = (error ?? {}) as { detail?: string };
  return <p className="text-sm text-red-600">{p.detail ?? "This brand is not available to you."}</p>;
}

export const Hidden = ({ tenantId }: { tenantId: string }) => <input type="hidden" name="tenant_id" value={tenantId} />;
