import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { SavedReports } from "@/components/saved-reports";
import { CsvLink, GroupPicker, RangeForm, ReportTable } from "@/components/finance-ui";
import { RULE_PRODUCTS, type RuleProduct } from "@/lib/products";
import { Loading, one, type Query } from "../../desk/ui";
import { BrandHeader, brandContext, Refused } from "../ui";

const GROUPS: [string, string][] = [["day", "Day"], ["month", "Month"], ["route", "Route"], ["product", "Product"]];
type Group = "day" | "month" | "route" | "product";

export default function BrandReportsPage({ searchParams }: PageProps<"/brand/reports">) {
  return <Suspense fallback={<Loading />}><Report searchParams={searchParams} /></Suspense>;
}

async function Report({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const { tenantId, suffix } = await brandContext(q);
  const group = (GROUPS.some(([g]) => g === one(q, "group_by")) ? one(q, "group_by") : "day") as Group;
  const range = { from: one(q, "from") ?? null, to: one(q, "to") ?? null };
  const product = (RULE_PRODUCTS.some(([p]) => p === one(q, "product")) ? one(q, "product") : null) as RuleProduct | null;
  const api = await serverApi();
  const [{ data: b, error }, { data: rows, error: rerr }] = await Promise.all([
    api.GET("/v1/tenants/{tenant_id}", { params: { path: { tenant_id: tenantId } } }),
    api.GET("/v1/tenants/{tenant_id}/reports/sales", { params: { path: { tenant_id: tenantId }, query: { group_by: group, product, ...range } } }),
  ]);
  if (!b) return <Refused error={error} />;
  return (
    <div className="flex flex-col gap-4 text-sm">
      <BrandHeader brand={b} suffix={suffix} active="/brand/reports" />
      <p className="max-w-3xl text-slate-600">Bookings ticketed on your storefront. Your margin is your markup plus fees.</p>
      <RangeForm from={range.from ?? undefined} to={range.to ?? undefined}>
        {suffix && <input type="hidden" name="tenant" value={tenantId} />}
        <GroupPicker value={group} options={GROUPS} />
        <select name="product" defaultValue={product ?? ""} className="rounded-lg border px-3 py-1.5" aria-label="Product">
          <option value="">All products</option>
          {RULE_PRODUCTS.map(([code, label]) => <option key={code} value={code}>{label}</option>)}
        </select>
      </RangeForm>
      <div><CsvLink path={`/v1/tenants/${tenantId}/reports/sales`} query={{ group_by: group, product, ...range }} /></div>
      {rows ? (
        <ReportTable rows={rows} columns={[["sales", "Sales"], ["supplier_cost", "Supplier cost"], ["markup", "Markup"], ["fees", "Fees"],
          ["refunded", "Refunded"], ["platform_margin", "Your margin"]]} />
      ) : <Refused error={rerr} />}
      {rows && <SavedReports kind="brand_sales" page={`/brand/reports${suffix}`} params={{ group_by: group, tenant_id: tenantId, ...(product ? { product } : {}) }} />}
    </div>
  );
}
