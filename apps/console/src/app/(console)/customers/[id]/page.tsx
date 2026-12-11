import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense, type ReactNode } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { money, StatusBadge, when } from "@/lib/format";
import { updateCustomer } from "../actions";
import { CustomerStatus } from "../status";

export default function CustomerPage({ params }: PageProps<"/customers/[id]">) {
  return (
    <div className="flex flex-col gap-6 text-sm">
      <Link href="/customers" className="font-medium text-indigo-600 hover:underline">← Customers</Link>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}><Customer params={params} /></Suspense>
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (<><dt className="text-slate-500">{label}</dt><dd>{children}</dd></>);
}

async function Customer({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const { data: c } = await api.GET("/v1/admin/customers/{customer_id}", { params: { path: { customer_id: id } } });
  if (!c) return <p className="text-red-600">Customer not found, or you do not have access.</p>;

  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold">{c.full_name}</h1>
        <CustomerStatus status={c.status} />
        <span className="text-slate-500">{c.customer_type === "company" ? "Company" : "Individual"} · {c.tenant_name}</span>
      </div>

      <div className="grid gap-3 sm:grid-cols-4">
        <Stat label="Bookings" value={String(c.booking_count)} />
        <Stat label="Saved travellers" value={String(c.traveller_count)} />
        <Stat label="Ticketed spend" value={c.spend.filter((s) => Number(s.ticketed_amount) > 0)
          .map((s) => money(s.ticketed_amount, s.currency)).join(" · ") || "—"} />
        <Stat label="Last booking" value={c.last_booking_at ? when(c.last_booking_at) : "—"} />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border bg-white p-5 shadow-xs">
          <h2 className="mb-3 font-semibold">Profile</h2>
          <dl className="grid grid-cols-[9rem_1fr] gap-y-1.5">
            <Row label="Email">{c.email ?? "—"}</Row>
            <Row label="Phone">{c.phone ?? "—"}</Row>
            <Row label="Source">{c.source === "partner" ? <>Agency customer · {c.partner_name}</> : "Self-service (storefront)"}</Row>
            <Row label="Login">{c.has_login ? <>{c.login_email}{c.login_last_sign_in_at && <span className="text-slate-500"> · last sign-in {when(c.login_last_sign_in_at)}</span>}</> : "No login"}</Row>
            {c.created_by_name && <Row label="Added by">{c.created_by_name}</Row>}
            <Row label="Customer since">{when(c.created_at)}</Row>
            <Row label="Updated">{when(c.updated_at)}</Row>
            {c.notes && <Row label="Notes"><span className="whitespace-pre-wrap">{c.notes}</span></Row>}
          </dl>
        </section>

        {c.can_manage ? (
          <section className="rounded-xl border bg-white p-5 shadow-xs">
            <h2 className="mb-3 font-semibold">Edit</h2>
            <ActionForm action={updateCustomer} className="grid grid-cols-2 gap-3">
              <input type="hidden" name="customer_id" value={c.id} />
              <Field label="Name"><input name="full_name" defaultValue={c.full_name} required minLength={2} className={inputClass} /></Field>
              <Field label="Type">
                <select name="customer_type" defaultValue={c.customer_type} className={inputClass}>
                  <option value="individual">Individual</option><option value="company">Company</option>
                </select>
              </Field>
              {c.has_login
                ? <Field label="Email (from login)"><input disabled value={c.email ?? ""} className={`${inputClass} bg-slate-50`} /></Field>
                : <Field label="Email"><input name="email" type="email" defaultValue={c.email ?? ""} className={inputClass} /></Field>}
              <Field label="Phone"><input name="phone" type="tel" defaultValue={c.phone ?? ""} className={inputClass} /></Field>
              <Field label="Status">
                <select name="status" defaultValue={c.status} className={inputClass}>
                  <option value="active">Active</option><option value="suspended">Suspended</option><option value="closed">Closed</option>
                </select>
              </Field>
              <div className="col-span-2"><Field label="Internal notes"><textarea name="notes" rows={3} defaultValue={c.notes ?? ""} className={inputClass} /></Field></div>
              <div><Submit>Save</Submit></div>
            </ActionForm>
          </section>
        ) : (
          <section className="rounded-xl border bg-slate-50 p-5 text-slate-500">You can view this customer but not change it.</section>
        )}
      </div>

      <section className="rounded-xl border bg-white p-5 shadow-xs">
        <h2 className="mb-3 font-semibold">Saved travellers</h2>
        {c.travellers.length === 0 ? <p className="text-slate-500">None.</p> : (
          <table>
            <thead><tr className="text-left text-slate-500"><th className="pr-4">Name</th><th className="pr-4">Born</th><th className="pr-4">Gender</th><th className="pr-4">Nationality</th><th className="pr-4">Document</th><th>Expires</th></tr></thead>
            <tbody>
              {c.travellers.map((t) => (
                <tr key={t.id} className="border-t">
                  <td className="py-1.5 pr-4">{[t.title, t.given_name, t.family_name].filter(Boolean).join(" ")}</td>
                  <td className="pr-4">{t.date_of_birth ?? "—"}</td><td className="pr-4">{t.gender}</td>
                  <td className="pr-4">{t.nationality ?? "—"}</td>
                  <td className="pr-4 font-mono">{t.document_type ? `${t.document_type} ` : ""}{t.document_number_masked ?? "—"}</td>
                  <td>{t.document_expiry ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="rounded-xl border bg-white p-5 shadow-xs">
        <h2 className="mb-3 font-semibold">Bookings</h2>
        {c.bookings.length === 0 ? <p className="text-slate-500">No bookings yet.</p> : (
          <table>
            <thead><tr className="text-left text-slate-500"><th className="pr-4">Reference</th><th className="pr-4">Status</th><th className="pr-4">Channel</th><th className="pr-4">Route</th><th className="pr-4">Departs</th><th className="pr-4">Provider</th><th className="pr-4 text-right">Total</th><th>Created</th></tr></thead>
            <tbody>
              {c.bookings.map((b) => (
                <tr key={b.id} className="border-t">
                  <td className="py-1.5 pr-4 font-mono"><Link href={`/bookings/${b.id}`} className="font-medium text-indigo-600 hover:underline">{b.reference}</Link></td>
                  <td className="pr-4"><StatusBadge status={b.status} /></td>
                  <td className="pr-4">{b.sales_channel}</td>
                  <td className="pr-4">{b.origin ? `${b.origin}→${b.destination}` : "—"}</td>
                  <td className="pr-4">{b.departure_at ? when(b.departure_at) : "—"}</td>
                  <td className="pr-4 text-slate-600">{b.provider_name ?? "—"}</td>
                  <td className="pr-4 text-right">{money(b.total_amount, b.currency)}</td>
                  <td className="text-slate-500">{when(b.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border bg-white px-4 py-3 shadow-xs">
      <div className="text-xs font-medium text-slate-500">{label}</div>
      <div className="mt-0.5 text-lg font-semibold">{value}</div>
    </div>
  );
}
