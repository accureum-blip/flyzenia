import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { when } from "@/lib/format";

type Status = "pending" | "accepted" | "cancelled" | "changed" | "all";
const STATUSES: Status[] = ["pending", "accepted", "changed", "cancelled", "all"];

export default function ScheduleChangesPage({ searchParams }: PageProps<"/bookings/schedule-changes">) {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Schedule changes</h1>
        <p className="text-sm text-slate-500">
          Airline changes reported by suppliers (Duffel webhooks). The customer is emailed and can accept the new times on their trip page;
          staff can accept from the booking.
        </p>
      </div>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
        <ChangeTable searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

function shift(was?: string | null, now?: string | null): string {
  if (!was || !now) return "—";
  const minutes = Math.round((new Date(now).getTime() - new Date(was).getTime()) / 60000);
  if (minutes === 0) return "same time";
  const abs = Math.abs(minutes);
  const text = abs >= 60 ? `${Math.floor(abs / 60)}h ${String(abs % 60).padStart(2, "0")}m` : `${abs}m`;
  return `${minutes > 0 ? "later" : "earlier"} by ${text}`;
}

async function ChangeTable({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const q = await searchParams;
  const status = (STATUSES.includes(q.status as Status) ? q.status : "pending") as Status;
  const api = await serverApi();
  const { data } = await api.GET("/v1/admin/schedule-changes", { params: { query: { status } } });
  const rows = data ?? [];
  return (
    <>
      <nav className="flex gap-3 text-sm">
        {STATUSES.map((s) => (
          <Link key={s} href={`/bookings/schedule-changes?status=${s}`}
                className={s === status ? "font-semibold text-slate-900" : "text-indigo-600 hover:underline"}>{s}</Link>
        ))}
      </nav>
      {rows.length === 0 ? <p className="text-sm text-slate-500">No {status === "all" ? "" : status} schedule changes.</p> : (
        <table className="text-sm">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="pr-6">Booking</th><th className="pr-6">Route</th><th className="pr-6">First departure was</th>
              <th className="pr-6">Change</th><th className="pr-6">Status</th><th className="pr-6">Detected</th><th className="pr-6">Customer emailed</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className="border-t">
                <td className="py-2 pr-6"><Link href={`/bookings/${r.booking_id}`} className="font-mono text-indigo-600 hover:underline">{r.reference}</Link>
                  <span className="ml-2 text-xs text-slate-500">{r.booking_status.replaceAll("_", " ")}</span></td>
                <td className="pr-6">{r.route ?? "—"}</td>
                <td className="pr-6">{r.first_departure_was ? when(r.first_departure_was) : "—"}</td>
                <td className="pr-6">{shift(r.first_departure_was, r.first_departure_now)}</td>
                <td className="pr-6">{r.status}</td>
                <td className="pr-6">{when(r.detected_at)}</td>
                <td className="pr-6">{r.customer_notified_at ? when(r.customer_notified_at) : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
