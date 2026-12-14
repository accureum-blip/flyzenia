import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { AccountShell, PageTitle } from "@/components/account-shell";
import { money } from "@/lib/format";
import { hasTicket, PRODUCT_LABEL, tripTitle } from "@/lib/trips";

export default function DocumentsPage() {
  return (
    <Suspense fallback={<p className="text-slate-500">Loading…</p>}>
      <AccountShell active="/account/documents" next="/account/documents">
        <PageTitle title="Tickets & receipts"
                   text="E-tickets, vouchers and receipts for every booking, as PDFs to download or print." />
        <Documents />
      </AccountShell>
    </Suspense>
  );
}

async function Documents() {
  const api = await serverApi({ storefront: true });
  const { data } = await api.GET("/v1/bookings", { params: { query: { limit: 200 } } });
  const rows = (data ?? []).filter((t) => hasTicket(t) || t.paid);
  if (rows.length === 0) return <p className="card p-6 text-slate-600">Documents appear here once a booking is paid.</p>;
  return (
    <div className="card overflow-x-auto p-2">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left">
            <th className="px-4 pt-3">Booking</th><th className="px-4 pt-3">Trip</th><th className="px-4 pt-3">PNR / confirmation</th>
            <th className="px-4 pt-3 text-right">Total</th><th className="px-4 pt-3">Documents</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((t) => (
            <tr key={t.id} className="border-t">
              <td className="px-4 py-3">
                <Link href={`/trips/${t.id}`} className="font-mono font-semibold text-slate-900 hover:text-brand">{t.reference}</Link>
                <div className="text-xs text-slate-500">Booked {new Date(t.created_at).toLocaleDateString("en-GB", { timeZone: "UTC" })}</div>
              </td>
              <td className="px-4 py-3">
                <div className="font-medium text-slate-900">{tripTitle(t)}</div>
                <div className="text-xs text-slate-500">
                  {PRODUCT_LABEL[t.product] ?? t.product}
                  {t.departure_at && ` · ${new Date(t.departure_at).toLocaleDateString("en-GB", { timeZone: "UTC" })}`}
                </div>
              </td>
              <td className="px-4 py-3 font-mono">{t.supplier_reference ?? "—"}</td>
              <td className="px-4 py-3 text-right font-semibold">{money(t.total_amount, t.currency)}</td>
              <td className="px-4 py-3">
                <span className="flex flex-wrap gap-3">
                  {hasTicket(t) && <a href={`/trips/${t.id}/documents/itinerary`} className="font-medium text-brand hover:underline">{t.product === "flight" ? "E-ticket" : "Voucher"} (PDF)</a>}
                  {t.paid && <a href={`/trips/${t.id}/documents/receipt`} className="font-medium text-brand hover:underline">Receipt (PDF)</a>}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
