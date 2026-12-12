import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { Loading, type Query } from "../../desk/ui";
import { setSupplier } from "../actions";
import { BrandHeader, brandContext, Hidden, Refused } from "../ui";

export default function SuppliersPage({ searchParams }: PageProps<"/brand/suppliers">) {
  return <Suspense fallback={<Loading />}><Suppliers searchParams={searchParams} /></Suspense>;
}

async function Suppliers({ searchParams }: { searchParams: Promise<Query> }) {
  const { tenantId, suffix } = await brandContext(await searchParams);
  const api = await serverApi();
  const path = { tenant_id: tenantId };
  const [{ data: b, error }, { data: rows, error: serr }] = await Promise.all([
    api.GET("/v1/tenants/{tenant_id}", { params: { path } }),
    api.GET("/v1/tenants/{tenant_id}/suppliers", { params: { path } }),
  ]);
  if (!b) return <Refused error={error} />;
  return (
    <div className="flex flex-col gap-6 text-sm">
      <BrandHeader brand={b} suffix={suffix} active="/brand/suppliers" />
      <p className="max-w-3xl text-slate-600">
        These are the suppliers the platform allows for white-label storefronts. You can switch one off for your storefront
        or change the order they are searched in (lower priority first). Searches already running are not affected. A supplier
        marked &ldquo;set by the platform&rdquo; was configured for you by our team; contact support to change it.
      </p>
      {!rows ? <Refused error={serr} /> : rows.length === 0 ? <p className="text-slate-500">No suppliers are available yet.</p> : (
        <table>
          <thead>
            <tr className="text-left text-slate-500">
              <th className="pr-4">Supplier</th><th className="pr-4">Product</th><th className="pr-4">Used</th>
              <th className="pr-4">Priority</th><th></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.provider_id} className="border-t align-middle">
                <td className="py-2 pr-4"><span className="font-medium">{r.name}</span> <span className="font-mono text-xs text-slate-500">{r.code}</span></td>
                <td className="pr-4">{r.product}</td>
                <td className={`pr-4 ${r.enabled ? "text-green-700" : "text-slate-500"}`}>{r.enabled ? "Yes" : "Switched off"}</td>
                <td className="pr-4">{r.priority}{!r.customised && <span className="text-slate-500"> (default)</span>}</td>
                <td>
                  {r.locked ? <span className="text-xs text-slate-500">Set by the platform</span> : (
                    <div className="flex flex-wrap items-end gap-2">
                      <ActionForm action={setSupplier} className="flex items-end gap-2">
                        <Hidden tenantId={b.id} />
                        <input type="hidden" name="provider_id" value={r.provider_id} />
                        <Field label="Use"><select name="enabled" defaultValue={r.enabled ? "1" : "0"} className={inputClass}>
                          <option value="1">Yes</option><option value="0">No</option>
                        </select></Field>
                        <Field label="Priority"><input name="priority" type="number" min={1} max={1000} defaultValue={r.priority} className={`${inputClass} w-20`} /></Field>
                        <Submit tone="plain">Save</Submit>
                      </ActionForm>
                      {r.customised && (
                        <ActionForm action={setSupplier}>
                          <Hidden tenantId={b.id} />
                          <input type="hidden" name="provider_id" value={r.provider_id} />
                          <input type="hidden" name="enabled" value="1" />
                          <input type="hidden" name="reset" value="1" />
                          <Submit tone="plain">Use default</Submit>
                        </ActionForm>
                      )}
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
