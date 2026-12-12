import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { money, QuoteBadge, StatusBadge, when } from "@/lib/format";

export default function PartnerActivityPage({ params }: PageProps<"/partners/[id]/activity">) {
  return (
    <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
      <Activity params={params} />
    </Suspense>
  );
}

async function Activity({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const { data: a, response } = await api.GET("/v1/admin/partners/{partner_id}/activity", { params: { path: { partner_id: id } } });
  if (response.status === 404) notFound();
  if (!a) return <p className="text-sm text-red-600">You do not have access to partner accounts.</p>;
  const n = a.counts;
  return (
    <div className="flex flex-col gap-8 text-sm">
      <header className="flex flex-col gap-2">
        <Link href={`/partners/${a.partner_id}`} className="font-medium text-indigo-600 hover:underline">← {a.partner_name}</Link>
        <h1 className="text-2xl font-semibold">{a.partner_name}: what the partner sees</h1>
        <p className="text-slate-600">
          Read-only view of the partner&apos;s desk. To change a booking, open it under Bookings; to act for the partner, raise a
          support ticket or ask one of their users.
          {a.partner_type === "corporate" && <> · <Link href={`/partners/${a.partner_id}/corporate`} className="font-medium text-indigo-600 hover:underline">Corporate set-up</Link></>}
        </p>
      </header>

      <dl className="flex flex-wrap gap-4">
        {([["Bookings (30 days)", n.bookings_30d], ["Awaiting payment / approval", n.awaiting_payment], ["In progress", n.in_progress],
           ["Open quotes", n.open_quotes], ["Customers", n.customers], ["Open tickets", n.open_tickets]] as const).map(([label, v]) => (
          <div key={label} className="min-w-36 rounded-lg border bg-white p-3">
            <dt className="text-xs text-slate-500">{label}</dt>
            <dd className="text-xl font-semibold tabular-nums">{v}</dd>
          </div>
        ))}
      </dl>

      <section>
        <h2 className="mb-2 font-semibold">Latest bookings</h2>
        {a.bookings.length === 0 ? <p className="text-slate-500">No bookings yet.</p> : (
          <table className="w-full max-w-6xl">
            <thead className="text-left text-xs text-slate-500">
              <tr><th className="py-1 pr-4">Reference</th><th className="pr-4">Status</th><th className="pr-4">Route</th><th className="pr-4">Departs</th>
                <th className="pr-4">Customer</th><th className="pr-4">Booked by</th><th className="pr-4 text-right">Total</th><th>Created</th></tr>
            </thead>
            <tbody>
              {a.bookings.map((b) => (
                <tr key={b.id} className="border-t">
                  <td className="py-1.5 pr-4"><Link href={`/bookings/${b.id}`} className="font-mono font-medium text-indigo-600 hover:underline">{b.reference}</Link></td>
                  <td className="pr-4"><StatusBadge status={b.status} /></td>
                  <td className="pr-4">{b.route || "—"}</td>
                  <td className="pr-4">{b.departure_at ? when(b.departure_at) : "—"}</td>
                  <td className="pr-4">{b.customer_name ?? "—"}</td>
                  <td className="pr-4">{b.booked_by_name ?? "—"}</td>
                  <td className="pr-4 text-right tabular-nums">{money(b.total_amount, b.currency)}</td>
                  <td>{when(b.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <div className="grid gap-8 lg:grid-cols-2">
        <section>
          <h2 className="mb-2 font-semibold">Latest quotes</h2>
          {a.quotes.length === 0 ? <p className="text-slate-500">No quotes yet.</p> : (
            <table className="w-full">
              <thead className="text-left text-xs text-slate-500">
                <tr><th className="py-1 pr-4">Quote</th><th className="pr-4">Status</th><th className="pr-4">Customer</th><th className="pr-4 text-right">Total</th><th>Valid until</th></tr>
              </thead>
              <tbody>
                {a.quotes.map((q) => (
                  <tr key={q.id} className="border-t">
                    <td className="py-1.5 pr-4 font-mono">{q.reference}</td>
                    <td className="pr-4"><QuoteBadge status={q.status} /></td>
                    <td className="pr-4">{q.customer_name}<div className="text-xs text-slate-500">by {q.created_by_name ?? "—"}</div></td>
                    <td className="pr-4 text-right tabular-nums">{money(q.total_amount, q.currency)}</td>
                    <td>{when(q.valid_until)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
        <section>
          <h2 className="mb-2 font-semibold">Newest customers</h2>
          {a.customers.length === 0 ? <p className="text-slate-500">No customers yet.</p> : (
            <table className="w-full">
              <thead className="text-left text-xs text-slate-500">
                <tr><th className="py-1 pr-4">Customer</th><th className="pr-4">Status</th><th className="pr-4 text-right">Bookings</th><th>Added</th></tr>
              </thead>
              <tbody>
                {a.customers.map((c) => (
                  <tr key={c.id} className="border-t">
                    <td className="py-1.5 pr-4">{c.full_name}<div className="text-xs text-slate-500">{c.email ?? "no email"}</div></td>
                    <td className="pr-4">{c.status}</td>
                    <td className="pr-4 text-right tabular-nums">{c.bookings}</td>
                    <td>{when(c.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>

      <section>
        <h2 className="mb-2 font-semibold">Support tickets</h2>
        {a.tickets.length === 0 ? <p className="text-slate-500">No tickets.</p> : (
          <ul className="flex max-w-3xl flex-col gap-1">
            {a.tickets.map((t) => (
              <li key={t.id} className="flex gap-3">
                <Link href={`/support/${t.id}`} className="font-mono font-medium text-indigo-600 hover:underline">{t.reference}</Link>
                <span>{t.subject}</span>
                <span className="text-slate-500">{t.category.replaceAll("_", " ")} · {t.status.replaceAll("_", " ")} · {when(t.created_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
