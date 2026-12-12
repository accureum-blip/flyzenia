import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { SavedReports } from "@/components/saved-reports";
import { CsvLink, GroupPicker, RangeForm, ReportTable } from "@/components/finance-ui";
import { Loading, one, type Query } from "../../desk/ui";

const GROUPS = [["agent", "Agent"], ["branch", "Branch"], ["customer", "Customer"], ["day", "Day"], ["month", "Month"]] as [string, string][];
type Group = "agent" | "branch" | "customer" | "day" | "month";

export default function MyReportsPage({ searchParams }: PageProps<"/company/reports">) {
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">Sales reports</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Bookings ticketed in the period, within what you may report on: the whole company, or your branch or team.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Report searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function Report({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const group = (GROUPS.some(([g]) => g === one(q, "group_by")) ? one(q, "group_by") : "agent") as Group;
  const range = { from: one(q, "from") ?? null, to: one(q, "to") ?? null };
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/partner/reports/sales", { params: { query: { group_by: group, ...range } } });
  if (!data) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  return (
    <>
      <RangeForm from={range.from ?? undefined} to={range.to ?? undefined}><GroupPicker value={group} options={GROUPS} /></RangeForm>
      <div><CsvLink path="/v1/partner/reports/sales" query={{ group_by: group, ...range }} /></div>
      <ReportTable rows={data} columns={[["sales", "Customers paid"], ["net", "You paid"], ["agency_markup", "Your markup"],
        ["commission", "Commission"], ["refunded", "Refunded"]]} />
      <SavedReports kind="partner_sales" page="/company/reports" params={{ group_by: group }} />
    </>
  );
}
