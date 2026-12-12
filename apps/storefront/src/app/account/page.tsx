import { serverApi } from "@flyzenia/web-core/server";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { ClaimForm } from "./claim-form";

/** Guests turn their session into an account here; their bookings come with them. */
export default function AccountPage() {
  return (
    <Suspense fallback={<p className="text-slate-500">Loading…</p>}>
      <Account />
    </Suspense>
  );
}

async function Account() {
  const api = await serverApi({ storefront: true });
  const [{ data: me }, { data: trips }] = await Promise.all([api.GET("/v1/me"), api.GET("/v1/bookings")]);
  if (!me) redirect("/login?next=/account");
  if (!me.is_guest) redirect("/trips");
  const contact = trips?.[0]?.contact_email ?? "";
  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Keep your bookings</h1>
        <p className="mt-1 text-slate-600">
          You booked as a guest. Add an email and password to see {trips?.length ? `your ${trips.length === 1 ? "booking" : `${trips.length} bookings`}` : "your bookings"} from any device and save travellers for next time.
        </p>
      </div>
      <ClaimForm email={contact} />
    </>
  );
}
