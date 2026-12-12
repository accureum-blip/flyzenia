import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { ActionForm, Submit } from "@/components/action-form";
import { AuthShell } from "@/components/auth-shell";
import { signOut } from "../login/actions";
import { acceptInvitation, declineInvitation } from "./actions";

/** Where people who already have an account land from an invitation email: accept or decline, signed in. */
export default function JoinPage({ searchParams }: PageProps<"/join">) {
  return (
    <Suspense fallback={<AuthShell><p className="text-sm text-slate-500">Loading your invitation…</p></AuthShell>}>
      <Join searchParams={searchParams} />
    </Suspense>
  );
}

async function Join({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { declined } = await searchParams;
  const api = await serverApi();
  const { data: partner } = await api.GET("/v1/partner");
  if (partner?.membership_status === "active") redirect("/company");

  return (
    <AuthShell>
      <div className="flex flex-col gap-5">
        {partner?.membership_status === "invited" ? (
          <>
            <div>
              <h1 className="text-3xl font-semibold">Join {partner.trading_name ?? partner.legal_name}</h1>
              <p className="mt-1.5 text-sm text-slate-500">
                You have been invited to work in the Flyzenia Console as{" "}
                <strong className="font-medium text-slate-700">
                  {partner.my_roles.map((r) => r.role_name + (r.scope_name ? ` (${r.scope_name})` : "")).join(", ")}
                </strong>.
              </p>
            </div>
            <ul className="list-disc space-y-1.5 rounded-lg bg-slate-50 p-4 pl-8 text-sm text-slate-600 ring-1 ring-slate-200">
              <li>You keep signing in with this email address and password.</li>
              <li>Your past bookings stay in your account.</li>
              <li>This account then belongs to {partner.legal_name}; its owners can manage your access.</li>
            </ul>
            <div className="flex flex-wrap items-start gap-3">
              <ActionForm action={acceptInvitation}><Submit>Accept invitation</Submit></ActionForm>
              <ActionForm action={declineInvitation}><Submit tone="plain">Decline</Submit></ActionForm>
            </div>
          </>
        ) : (
          <div>
            <h1 className="text-3xl font-semibold">{declined ? "Invitation declined" : "No pending invitation"}</h1>
            <p className="mt-1.5 text-sm text-slate-500">
              {declined
                ? "Nothing has changed on your account. You can close this page."
                : "There is no invitation waiting for this account. It may have been withdrawn, or sent to another email address."}
            </p>
            <p className="mt-4 text-sm">
              <Link href="/" className="font-medium text-indigo-600 hover:text-indigo-800">Go to the console →</Link>
            </p>
          </div>
        )}
        <form action={signOut} className="border-t pt-4 text-sm text-slate-500">
          Not you? <button className="font-medium text-indigo-600 hover:text-indigo-800">Sign out</button>
        </form>
      </div>
    </AuthShell>
  );
}
