import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { money, StatusBadge, when } from "@/lib/format";
import { requireMe } from "@/lib/session";

export default function PromotionPage({ params }: { params: Promise<{ id: string }> }) {
  return (
    <Suspense fallback={<p className="text-sm text-slate-400">Loading…</p>}>
      <Redemptions params={params} />
    </Suspense>
  );
}

async function Redemptions({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  await requireMe();
  const api = await serverApi();
  const [{ data: all }, { data: used, error }] = await Promise.all([
    api.GET("/v1/admin/promotions"),
    api.GET("/v1/admin/promotions/{promotion_id}/redemptions", { params: { path: { promotion_id: id } } }),
  ]);
  const p = all?.find((x) => x.id === id);
  if (!p || !used) return <p className="text-sm text-slate-600">{(error as { detail?: string })?.detail ?? "Not found."}</p>;
  return (
    <div className="flex flex-col gap-6">
      <header>
        <Link href="/promotions" className="text-sm text-indigo-600 hover:underline">← Promo codes &amp; offers</Link>
        <h1 className="mt-1 text-2xl font-semibold">{p.name}</h1>
        <p className="text-sm text-slate-600">
          {p.code ? <>Code <span className="font-mono">{p.code}</span></> : "Automatic offer"} · {p.uses} use{p.uses === 1 ? "" : "s"}
          {Object.entries(p.discount_given).map(([c, a]) => ` · ${money(a, c)} given`)}
        </p>
      </header>
      <table className="text-sm">
        <thead>
          <tr className="text-left text-slate-500">
            <th className="pr-4">Booking</th><th className="pr-4">Customer</th><th className="pr-4">Status</th>
            <th className="pr-4 text-right">Paid</th><th className="pr-4 text-right">Discount</th><th>When</th>
          </tr>
        </thead>
        <tbody>
          {used.length === 0 && <tr className="border-t"><td colSpan={6} className="py-4 text-slate-500">Not used yet.</td></tr>}
          {used.map((r) => (
            <tr key={r.booking_id} className="border-t">
              <td className="py-1.5 pr-4"><Link href={`/bookings/${r.booking_id}`} className="font-mono text-indigo-600 hover:underline">{r.reference}</Link></td>
              <td className="pr-4">{r.email}</td>
              <td className="pr-4"><StatusBadge status={r.status} /></td>
              <td className="pr-4 text-right">{money(r.total_amount, r.currency)}</td>
              <td className="pr-4 text-right">{money(r.amount, r.currency)}</td>
              <td className="text-slate-500">{when(r.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-xs text-slate-500">Bookings that expired unpaid or the supplier refused no longer count as uses.</p>
    </div>
  );
}
