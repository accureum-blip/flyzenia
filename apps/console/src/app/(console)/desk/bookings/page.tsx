import type { paths } from "@flyzenia/api-client";
import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { CsvLink } from "@/components/finance-ui";
import { STATUSES } from "@/lib/format";
import { BookingTable, DeskRefused, Loading, one, type Query } from "../ui";

type ListQuery = NonNullable<paths["/v1/partner/bookings"]["get"]["parameters"]["query"]>;

export default function DeskBookingsPage({ searchParams }: PageProps<"/desk/bookings">) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Bookings</h1>
      <form className="flex gap-3 text-sm">
        <input name="reference" placeholder="Reference (FZ…)" className="rounded-lg border px-3 py-1.5" />
        <select name="status" defaultValue="" className="rounded-lg border px-3 py-1.5" aria-label="Status">
          <option value="">Any status</option>
          {STATUSES.map((s) => <option key={s} value={s}>{s.replaceAll("_", " ")}</option>)}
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
  const query: ListQuery = {
    status: one(q, "status") as ListQuery["status"], reference: one(q, "reference"), mine: one(q, "mine") === "true", limit: 100,
  };
  const { data, error } = await api.GET("/v1/partner/bookings", { params: { query } });
  if (!data) return <DeskRefused error={error} />;
  const csv = { status: query.status ?? undefined, reference: query.reference ?? undefined,
                mine: query.mine ? "true" : undefined, limit: "1000", format: "csv" };
  return (
    <div className="flex flex-col gap-3">
      <div><CsvLink path="/v1/partner/bookings" query={csv}>Download CSV (up to 1,000 bookings)</CsvLink></div>
      <BookingTable rows={data} />
    </div>
  );
}
