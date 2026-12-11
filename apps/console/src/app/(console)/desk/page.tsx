import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { money } from "@/lib/format";
import { BookingTable, DeskRefused, Loading } from "./ui";

export default function DeskPage() {
  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center gap-4">
        <h1 className="text-2xl font-semibold">Agent desk</h1>
        <Link href="/desk/search" className="rounded-lg bg-slate-900 px-3 py-1.5 text-sm text-white">New search</Link>
        <Link href="/desk/customers" className="rounded-lg border px-3 py-1.5 text-sm">Customers</Link>
      </div>
      <Suspense fallback={<Loading />}><Dashboard /></Suspense>
    </div>
  );
}

function Tile({ label, value, href }: { label: string; value: string | number; href?: string }) {
  const body = (<><div className="text-2xl font-semibold">{value}</div><div className="text-xs text-slate-500">{label}</div></>);
  return href ? <Link href={href} className="rounded-lg border p-4 hover:bg-slate-50">{body}</Link> : <div className="rounded-lg border p-4">{body}</div>;
}

async function Dashboard() {
  const api = await serverApi();
  const { data: d, error } = await api.GET("/v1/partner/dashboard");
  if (!d) return <DeskRefused error={error} />;
  return (
    <>
      <p className="text-sm text-slate-500">Showing: {d.scope_label}</p>
      <div className="grid max-w-4xl grid-cols-3 gap-3 md:grid-cols-6">
        <Tile label="Bookings this month" value={d.bookings_this_month} href="/desk/bookings" />
        <Tile label="Sales this month" value={money(d.sales_this_month, d.currency)} />
        <Tile label="Awaiting payment" value={d.awaiting_payment} href="/desk/bookings?status=pending_payment" />
        <Tile label="In progress" value={d.in_progress} href="/desk/bookings" />
        <Tile label="Open quotes" value={d.open_quotes} href="/desk/quotes?status=open" />
        <Tile label="Customers" value={d.customers} href="/desk/customers" />
      </div>
      <section>
        <h2 className="mb-2 font-semibold">Recent bookings</h2>
        <BookingTable rows={d.recent_bookings} />
      </section>
    </>
  );
}
