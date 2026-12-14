import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { AccountShell, PageTitle } from "@/components/account-shell";
import { TripCard } from "@/components/trip-card";
import { daysUntil, tripGroup } from "@/lib/trips";
import { ClaimForm } from "./claim-form";

/** Account overview; guests turn their session into an account here and keep their bookings. */
export default function AccountPage() {
  return (
    <Suspense fallback={<p className="text-slate-500">Loading…</p>}>
      <AccountShell active="/account" next="/account">
        <Overview />
      </AccountShell>
    </Suspense>
  );
}

async function Overview() {
  const api = await serverApi({ storefront: true });
  const [{ data: me }, { data: trips }, { data: travellers }, { data: tickets }] = await Promise.all([
    api.GET("/v1/me"), api.GET("/v1/bookings", { params: { query: { limit: 200 } } }), api.GET("/v1/me/travellers"),
    api.GET("/v1/support/tickets", { params: { query: { status: "active" } } }),
  ]);
  if (!me) return null;
  const all = trips ?? [];
  if (me.is_guest) {
    return (
      <>
        <PageTitle title="Keep your bookings"
                   text={<>You booked as a guest. Add an email and password to see {all.length ? `your ${all.length === 1 ? "booking" : `${all.length} bookings`}` : "your bookings"} from any device and save travellers for next time.</>} />
        <ClaimForm email={all[0]?.contact_email ?? ""} />
      </>
    );
  }
  const upcoming = all.filter((t) => tripGroup(t) === "upcoming")
    .sort((a, b) => (a.departure_at ?? "").localeCompare(b.departure_at ?? ""));
  const next = upcoming[0];
  const days = next?.departure_at ? daysUntil(next.departure_at) : null;
  const stats: [string, number, string][] = [
    ["Upcoming trips", upcoming.length, "/trips"],
    ["All bookings", all.length, "/trips?show=past"],
    ["Saved travellers", travellers?.length ?? 0, "/travellers"],
    ["Open help requests", tickets?.total ?? 0, "/account/requests"],
  ];
  const first = (me.full_name ?? "").split(" ")[0];
  return (
    <>
      <PageTitle title={`Hello${first ? `, ${first}` : ""}`} text="Everything about your trips in one place." />
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {stats.map(([label, n, href]) => (
          <Link key={label} href={href} className="rounded-2xl bg-white p-5 shadow-sm transition hover:shadow-md">
            <span className="block text-3xl font-semibold text-slate-900">{n}</span>
            <span className="text-sm text-slate-500">{label}</span>
          </Link>
        ))}
      </div>
      <section className="flex flex-col gap-3">
        <div className="flex items-end justify-between">
          <h2 className="text-xl font-semibold text-slate-900">
            {next ? <>Your next trip{days !== null && days >= 0 && <span className="ml-2 text-sm font-normal text-slate-500">{days === 0 ? "today" : `in ${days} day${days === 1 ? "" : "s"}`}</span>}</> : "No trips coming up"}
          </h2>
          <Link href="/trips" className="text-sm font-medium text-brand hover:underline">All trips →</Link>
        </div>
        {next ? <TripCard t={next} /> : (
          <div className="card flex flex-wrap items-center justify-between gap-3 p-6">
            <p className="text-slate-600">Ready for the next one? Browse our latest offers.</p>
            <Link href="/" className="rounded-full bg-brand px-5 py-2 text-sm font-semibold text-white">Find a trip</Link>
          </div>
        )}
      </section>
      <section className="grid gap-4 sm:grid-cols-3">
        {[["/account/documents", "Tickets & receipts", "Download e-tickets, vouchers and receipts"],
          ["/account/profile", "Profile & security", "Update your name, phone and password"],
          ["/contact", "Contact us", "Questions about a booking? We reply within 24 hours"]].map(([href, title, text]) => (
          <Link key={href} href={href} className="rounded-2xl border bg-white p-5 transition hover:border-brand/40 hover:shadow-md">
            <span className="block font-semibold text-slate-900">{title}</span>
            <span className="text-sm text-slate-500">{text}</span>
          </Link>
        ))}
      </section>
    </>
  );
}
