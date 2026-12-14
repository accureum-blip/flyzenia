import Link from "next/link";
import { Suspense } from "react";
import { AuthShell } from "@/components/auth-shell";
import { crmSite } from "@/lib/site";
import { LoginForm } from "./login-form";

type Query = Promise<Record<string, string | string[] | undefined>>;

export default function LoginPage({ searchParams }: PageProps<"/login">) {
  return (
    <Suspense fallback={<AuthShell><LoginForm /></AuthShell>}>
      <SiteLogin searchParams={searchParams} />
    </Suspense>
  );
}

/** The platform's CRM (main website /crm) or an agency's (its website /crm), each with its own sign-in. */
async function SiteLogin({ searchParams }: { searchParams: Query }) {
  const [site, q] = await Promise.all([crmSite(), searchParams]);
  const agency = site && site.kind !== "platform" ? site : null;
  const next = typeof q.next === "string" ? q.next : undefined;
  return (
    <AuthShell brand={agency && { name: agency.display_name, logoUrl: agency.logo_url }}>
      <div className="flex flex-col gap-6">
        <Notice error={q.error} next={next} />
        <LoginForm next={next} title={agency ? `Sign in to the ${agency.display_name} CRM` : undefined}
          subtitle={agency ? "For your team's staff accounts. Customers sign in on the website." : undefined} />
        {!agency && (
          <p className="border-t pt-5 text-center text-sm text-slate-500">
            Travel business?{" "}
            <Link href="/apply" className="font-medium text-indigo-600 hover:text-indigo-800">Apply to become a partner →</Link>
          </p>
        )}
      </div>
    </AuthShell>
  );
}

function Notice({ error, next }: { error: string | string[] | undefined; next?: string }) {
  if (next === "/join") {
    return (
      <p className="rounded-lg bg-indigo-50 p-3 text-sm text-indigo-800 ring-1 ring-indigo-200">
        Sign in with your existing Flyzenia email and password to see your invitation.
      </p>
    );
  }
  const text = error === "invitation"
    ? "That invitation link is invalid or has expired. Ask whoever invited you to send a new one."
    : error === "other_site" ? "You were signed out: that account does not belong to this CRM. Use your own company's CRM address." : null;
  if (!text) return null;
  return <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700 ring-1 ring-red-200">{text}</p>;
}
