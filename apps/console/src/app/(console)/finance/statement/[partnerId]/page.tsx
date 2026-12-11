import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { CsvLink, RangeForm, StatementView } from "@/components/finance-ui";
import { Loading, one, type Query } from "../../../desk/ui";

export default function StatementPage({ params, searchParams }: PageProps<"/finance/statement/[partnerId]">) {
  return <Suspense fallback={<Loading />}><Statement params={params} searchParams={searchParams} /></Suspense>;
}

async function Statement({ params, searchParams }: { params: Promise<{ partnerId: string }>; searchParams: Promise<Query> }) {
  const [{ partnerId }, q] = await Promise.all([params, searchParams]);
  const query = { from: one(q, "from") ?? null, to: one(q, "to") ?? null };
  const api = await serverApi();
  const { data: s, error } = await api.GET("/v1/admin/finance/partners/{partner_id}/statement", {
    params: { path: { partner_id: partnerId }, query },
  });
  if (!s) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  return (
    <div className="flex flex-col gap-4">
      <header className="flex flex-wrap items-baseline gap-4">
        <h1 className="text-2xl font-semibold">Statement: {s.partner_name}</h1>
        <CsvLink path={`/v1/admin/finance/partners/${partnerId}/statement`} query={query} />
      </header>
      <RangeForm from={s.date_from} to={s.date_to} />
      <StatementView s={s} invoiceHref={(id) => `/finance/invoices/${id}`} />
    </div>
  );
}
