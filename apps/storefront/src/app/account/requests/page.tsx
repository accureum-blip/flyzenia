import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { AccountShell, PageTitle } from "@/components/account-shell";
import { tripTitle } from "@/lib/trips";
import { REQUEST_STATUS } from "@/lib/requests";
import { NewRequestForm } from "./forms";


export default function RequestsPage() {
  return (
    <Suspense fallback={<p className="text-slate-500">Loading…</p>}>
      <AccountShell active="/account/requests" next="/account/requests">
        <PageTitle title="Help requests" text="Ask our team about a booking, a change or a refund, and follow the conversation here." />
        <Requests />
      </AccountShell>
    </Suspense>
  );
}

async function Requests() {
  const api = await serverApi({ storefront: true });
  const [{ data: list }, { data: trips }] = await Promise.all([
    api.GET("/v1/support/tickets", { params: { query: { status: "all", limit: 100 } } }),
    api.GET("/v1/bookings", { params: { query: { limit: 100 } } }),
  ]);
  const items = list?.items ?? [];
  return (
    <>
      {items.length > 0 && (
        <div className="flex flex-col gap-3">
          {items.map((t) => {
            const [label, tone] = REQUEST_STATUS[t.status] ?? [t.status, "bg-slate-100 text-slate-700"];
            return (
              <Link key={t.id} href={`/account/requests/${t.id}`}
                    className="card flex flex-wrap items-center justify-between gap-3 p-5 transition hover:shadow-md">
                <span>
                  <span className="block font-semibold text-slate-900">{t.subject}</span>
                  <span className="text-sm text-slate-500">
                    <span className="font-mono">{t.reference}</span>{t.booking_reference && <> · booking <span className="font-mono">{t.booking_reference}</span></>}
                    {" · "}updated {new Date(t.last_message_at).toLocaleDateString("en-GB", { timeZone: "UTC" })}
                  </span>
                </span>
                <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${tone}`}>{label}</span>
              </Link>
            );
          })}
        </div>
      )}
      <NewRequestForm bookings={(trips ?? []).map((t) => ({ reference: t.reference, label: tripTitle(t) }))} />
    </>
  );
}
