import type { ReactNode } from "react";

const POINTS = [
  { title: "One console, every role", text: "Agencies, corporates, brands and operations work from the same place." },
  { title: "Live fares and ticketing", text: "Search, quote, book and service trips across connected providers." },
  { title: "Money you can trust", text: "Wallets, credit, invoices and a reconciled ledger, built in." },
];

export interface ShellBrand {
  name: string;
  logoUrl: string | null;
}

/** Split-screen frame for sign-in and account set-up pages. On an agency's CRM it carries the agency's brand. */
export function AuthShell({ children, brand }: { children: ReactNode; brand?: ShellBrand | null }) {
  return (
    <main className="grid min-h-screen flex-1 lg:grid-cols-[1.05fr_1fr]">
      <section className="relative hidden overflow-hidden bg-[radial-gradient(110%_80%_at_0%_0%,#4338ca_0%,#1e1b4b_45%,#0f172a_100%)] p-12 text-white lg:flex lg:flex-col lg:justify-between">
        <div className="pointer-events-none absolute -right-32 top-1/4 h-96 w-96 rounded-full bg-fuchsia-500/25 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-40 -left-20 h-96 w-96 rounded-full bg-indigo-400/20 blur-3xl" />
        <svg className="pointer-events-none absolute inset-0 h-full w-full text-white/[0.07]" aria-hidden>
          <defs>
            <pattern id="auth-grid" width="32" height="32" patternUnits="userSpaceOnUse">
              <path d="M32 0H0v32" fill="none" stroke="currentColor" />
            </pattern>
          </defs>
          <rect width="100%" height="100%" fill="url(#auth-grid)" />
        </svg>
        <svg className="pointer-events-none absolute right-10 top-16 h-40 w-[28rem] text-white/30" viewBox="0 0 400 140" fill="none" aria-hidden>
          <path d="M5 130C90 20 260 0 390 40" stroke="currentColor" strokeWidth="1.5" strokeDasharray="5 7" />
          <circle cx="5" cy="130" r="4" fill="currentColor" />
          <circle cx="390" cy="40" r="4" fill="currentColor" />
        </svg>

        {brand ? (
          <div className="relative flex items-center gap-3">
            {brand.logoUrl && (
              // eslint-disable-next-line @next/next/no-img-element -- logo from the storage host
              <img src={brand.logoUrl} alt="" className="h-12 max-w-40 rounded-lg bg-white object-contain p-1.5" />
            )}
            <span className="text-lg font-semibold tracking-tight">{brand.name}</span>
          </div>
        ) : (
        <div className="relative flex items-center gap-3">
          <span className="grid h-10 w-10 place-items-center rounded-xl bg-gradient-to-br from-indigo-400 via-violet-500 to-fuchsia-500 shadow-lg shadow-indigo-950/50">
            <svg viewBox="0 0 24 24" className="h-5 w-5" fill="currentColor" aria-hidden>
              <path d="M21 15.5v-2l-8-5V3.5a1.5 1.5 0 00-3 0V8.5l-8 5v2l8-2.5V18l-2 1.5V21l3.5-1 3.5 1v-1.5L13 18v-5z" />
            </svg>
          </span>
          <span className="text-lg font-semibold tracking-tight">Flyzenia</span>
        </div>
        )}

        {brand ? (
          <div className="relative max-w-md">
            <h2 className="text-4xl font-semibold leading-tight tracking-tight !text-white">{brand.name} CRM</h2>
            <p className="mt-4 text-indigo-200/80">Bookings, customers, pricing and your website, in one place for your team.</p>
          </div>
        ) : (
        <div className="relative max-w-md">
          <h2 className="text-4xl font-semibold leading-tight tracking-tight !text-white">
            The travel platform behind every booking.
          </h2>
          <ul className="mt-10 flex flex-col gap-5">
            {POINTS.map((p) => (
              <li key={p.title} className="flex gap-3">
                <span className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full bg-white/10 ring-1 ring-white/20">
                  <svg viewBox="0 0 24 24" className="h-3.5 w-3.5 text-indigo-200" fill="none" stroke="currentColor" strokeWidth={3} aria-hidden>
                    <path d="M5 12l5 5L20 7" />
                  </svg>
                </span>
                <span>
                  <span className="block font-medium">{p.title}</span>
                  <span className="text-sm text-indigo-200/80">{p.text}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
        )}

        <p className="relative text-xs text-indigo-200/60">
          {brand ? `${brand.name} team only · Access is by invitation only.` : "© Flyzenia · Access is by invitation only."}
        </p>
      </section>

      <section className="flex items-center justify-center bg-white p-8">
        <div className="animate-fade-up w-full max-w-sm">{children}</div>
      </section>
    </main>
  );
}
