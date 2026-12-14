import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { AccountShell, PageTitle } from "@/components/account-shell";
import { TripCard } from "@/components/trip-card";
import { tripGroup } from "@/lib/trips";

const TABS = [["upcoming", "Upcoming"], ["past", "Past"], ["cancelled", "Cancelled"], ["incomplete", "Not completed"]] as const;
type Tab = (typeof TABS)[number][0];

export default function TripsPage({ searchParams }: PageProps<"/trips">) {
  return (
    <Suspense fallback={<p className="text-slate-500">Loading…</p>}>
      <Trips searchParams={searchParams} />
    </Suspense>
  );
}

async function Trips({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const q = await searchParams;
  const tab: Tab = TABS.find(([k]) => k === q.show)?.[0] ?? "upcoming";
  return (
    <AccountShell active="/trips" next="/trips">
      <PageTitle title="My trips" text="Your booking history, e-tickets, PNRs and receipts." />
      <TripList tab={tab} />
    </AccountShell>
  );
}

async function TripList({ tab }: { tab: Tab }) {
  const api = await serverApi({ storefront: true });
  const { data } = await api.GET("/v1/bookings", { params: { query: { limit: 200 } } });
  const all = data ?? [];
  const counts = Object.fromEntries(TABS.map(([k]) => [k, all.filter((t) => tripGroup(t) === k).length]));
  const shown = all.filter((t) => tripGroup(t) === tab);
  if (tab === "upcoming") shown.sort((a, b) => (a.departure_at ?? "").localeCompare(b.departure_at ?? ""));
  return (
    <>
      <nav className="flex flex-wrap gap-2">
        {TABS.map(([k, label]) => (
          <Link key={k} href={k === "upcoming" ? "/trips" : `/trips?show=${k}`}
                className={`rounded-full px-4 py-1.5 text-sm font-medium ${k === tab ? "bg-slate-900 text-white" : "bg-white text-slate-600 hover:text-brand"}`}>
            {label} <span className="opacity-60">{counts[k]}</span>
          </Link>
        ))}
      </nav>
      {shown.length === 0 ? (
        <div className="card flex flex-col items-center gap-3 p-10 text-center">
          <span className="grid h-14 w-14 place-items-center rounded-full bg-brand-soft text-2xl text-brand">✈︎</span>
          <p className="text-slate-600">{tab === "upcoming" ? "No upcoming trips. Where would you like to go?" : "Nothing here yet."}</p>
          {tab === "upcoming" && <Link href="/" className="rounded-full bg-brand px-5 py-2 text-sm font-semibold text-white">Start searching</Link>}
        </div>
      ) : (
        <div className="flex flex-col gap-4">{shown.map((t) => <TripCard key={t.id} t={t} />)}</div>
      )}
    </>
  );
}
