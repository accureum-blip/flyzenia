import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { AccountShell, PageTitle } from "@/components/account-shell";
import { PasswordForm, ProfileForm } from "./forms";

export default function ProfilePage() {
  return (
    <Suspense fallback={<p className="text-slate-500">Loading…</p>}>
      <AccountShell active="/account/profile" next="/account/profile">
        <PageTitle title="Profile & security" text="Your details are used to fill in bookings and to contact you about your trips." />
        <Profile />
      </AccountShell>
    </Suspense>
  );
}

async function Profile() {
  const api = await serverApi({ storefront: true });
  const { data: a } = await api.GET("/v1/me/account");
  if (!a) return <p className="text-slate-600">Your profile is not available right now.</p>;
  const when = (iso: string | null) => iso ? new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }) + " UTC" : "—";
  return (
    <>
      <ProfileForm name={a.full_name ?? ""} phone={a.phone ?? ""} email={a.email ?? ""} />
      <PasswordForm />
      <section className="card grid gap-4 p-6 text-sm sm:grid-cols-3">
        <div><span className="block text-slate-500">Member since</span><strong className="text-slate-900">{when(a.created_at)}</strong></div>
        <div><span className="block text-slate-500">Last sign-in</span><strong className="text-slate-900">{when(a.last_sign_in_at)}</strong></div>
        <div><span className="block text-slate-500">Password last changed here</span><strong className="text-slate-900">{when(a.password_changed_at)}</strong></div>
      </section>
    </>
  );
}
