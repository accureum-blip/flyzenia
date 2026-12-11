import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ClientStatus } from "@/components/api-client-ui";
import { Loading } from "../../desk/ui";

export default function CompanyApiPage() {
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">API access</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Connect your own website or systems: search and book flights through the API, paid from your account. Manage
          keys, allowed addresses and webhooks here. To get a new API client or change plan, contact your account manager.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Clients /></Suspense>
    </div>
  );
}

async function Clients() {
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/partner/api-clients");
  if (!data) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  if (data.length === 0) return <p className="text-sm text-slate-500">Your company has no API clients yet.</p>;
  return (
    <ul className="flex flex-col gap-2 text-sm">
      {data.map((c) => (
        <li key={c.id} className="flex items-center gap-3">
          <Link href={`/company/api/${c.id}`} className="text-indigo-600 hover:underline">{c.name}</Link>
          <ClientStatus status={c.status} />
          <span className="text-slate-600">{c.plan_name ?? "no plan"} · {c.active_keys} active keys · {c.requests_this_month.toLocaleString()} requests this month</span>
        </li>
      ))}
    </ul>
  );
}
