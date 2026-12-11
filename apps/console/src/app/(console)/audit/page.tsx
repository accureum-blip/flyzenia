import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";

export default function AuditPage() {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Audit log</h1>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
        <AuditTable />
      </Suspense>
    </div>
  );
}

async function AuditTable() {
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/admin/audit-logs", { params: { query: { limit: 100 } } });
  if (error || !data) {
    return <p className="text-sm text-red-600">You do not have access to the audit log.</p>;
  }
  if (data.length === 0) return <p className="text-sm text-slate-500">No audit entries yet.</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-6">When</th><th className="pr-6">Action</th><th className="pr-6">Resource</th>
          <th className="pr-6">Actor</th><th>Correlation id</th>
        </tr>
      </thead>
      <tbody>
        {data.map((e) => (
          <tr key={e.id} className="border-t">
            <td className="pr-6 py-1">{new Date(e.occurred_at).toISOString().replace("T", " ").slice(0, 19)}</td>
            <td className="pr-6 font-mono">{e.action}</td>
            <td className="pr-6">{e.resource_type}:{e.resource_id}</td>
            <td className="pr-6 font-mono text-xs">{e.actor_user_id ?? e.actor_type}</td>
            <td className="font-mono text-xs text-slate-500">{e.correlation_id}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
