import type { paths } from "@flyzenia/api-client";
import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { DeskRefused, Loading, one, type Query, QuoteTable } from "../ui";

type ListQuery = NonNullable<paths["/v1/partner/quotes"]["get"]["parameters"]["query"]>;

export default function QuotesPage({ searchParams }: PageProps<"/desk/quotes">) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Quotes</h1>
      <form className="flex gap-3 text-sm">
        <select name="status" defaultValue="" className="rounded-lg border px-3 py-1.5" aria-label="Status">
          <option value="">Any status</option>
          {["open", "sent", "booked", "expired", "cancelled"].map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <label className="flex items-center gap-1"><input type="checkbox" name="mine" value="true" /> Only mine</label>
        <button className="rounded-lg bg-slate-900 px-3 py-1.5 text-white">Filter</button>
      </form>
      <Suspense fallback={<Loading />}><List searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function List({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const api = await serverApi();
  const query: ListQuery = { status: one(q, "status") as ListQuery["status"], mine: one(q, "mine") === "true", limit: 100 };
  const { data, error } = await api.GET("/v1/partner/quotes", { params: { query } });
  return data ? <QuoteTable rows={data} /> : <DeskRefused error={error} />;
}
