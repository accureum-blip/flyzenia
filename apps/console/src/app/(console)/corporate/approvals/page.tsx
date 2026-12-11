import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { Loading, one, type Query } from "../../desk/ui";
import { ApprovalTable, NotCorporate } from "../ui";

const FILTERS = [["pending", "Waiting"], ["approved", "Approved"], ["rejected", "Rejected"], ["expired", "Expired"], ["cancelled", "Withdrawn"], ["", "All"]];

export default function ApprovalsPage({ searchParams }: PageProps<"/corporate/approvals">) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Approvals</h1>
      <Suspense fallback={<Loading />}><Inbox searchParams={searchParams} /></Suspense>
    </div>
  );
}

type Status = "pending" | "approved" | "rejected" | "expired" | "cancelled";

async function Inbox({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const status = (one(q, "status") ?? (q.status === "" ? "" : "pending")) as Status | "";
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/corporate/approvals", { params: { query: status ? { status } : {} } });
  if (!data) return <NotCorporate error={error} />;
  return (
    <div className="flex flex-col gap-4 text-sm">
      <nav className="flex gap-3">
        {FILTERS.map(([value, label]) => (
          <Link key={value} href={`/corporate/approvals?status=${value}`}
                className={status === value ? "font-semibold underline" : "text-sky-700"}>{label}</Link>
        ))}
      </nav>
      <p className="text-slate-500">
        Open a trip to approve or reject it. An approved trip is charged to the company account and booked straight away;
        requests not decided before the airline&apos;s offer runs out expire.
      </p>
      <ApprovalTable rows={data} />
    </div>
  );
}
