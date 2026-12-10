import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { money, STATUS_LABEL } from "@/lib/format";

export default function TripsPage() {
  return (
    <>
      <h1 className="text-2xl font-semibold">My trips</h1>
      <Suspense fallback={<p className="text-gray-500">Loading…</p>}>
        <Trips />
      </Suspense>
    </>
  );
}

async function Trips() {
  const api = await serverApi({ storefront: true });
  const { data, response } = await api.GET("/v1/bookings");
  if (response.status === 401) redirect("/login?next=/trips");
  if (!data?.length) return <p className="text-gray-600">No bookings yet. <Link href="/" className="text-sky-700 underline">Find a flight</Link></p>;
  return (
    <ul className="flex flex-col gap-3">
      {data.map((b) => (
        <li key={b.id}>
          <Link href={`/trips/${b.id}`} className="flex items-center justify-between rounded-xl border bg-white p-4 hover:border-sky-400">
            <div>
              <div className="font-mono font-semibold">{b.reference}</div>
              <div className="text-sm text-gray-500">
                {b.origin} → {b.destination}
                {b.departure_at && ` · ${new Date(b.departure_at).toLocaleDateString("en-GB", { timeZone: "UTC" })}`}
                {b.lead_passenger && ` · ${b.lead_passenger}`}
              </div>
            </div>
            <div className="text-right">
              <div className="text-sm">{STATUS_LABEL[b.status] ?? b.status}</div>
              <div className="font-semibold">{money(b.total_amount, b.currency)}</div>
            </div>
          </Link>
        </li>
      ))}
    </ul>
  );
}
