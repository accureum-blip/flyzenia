import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { addTraveller, removeTraveller, updateCustomer } from "../../actions";
import { BookingTable, DeskRefused, Loading, QuoteTable } from "../../ui";

export default function CustomerPage({ params }: PageProps<"/desk/customers/[id]">) {
  return <Suspense fallback={<Loading />}><Customer params={params} /></Suspense>;
}

async function Customer({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const { data: c, error } = await api.GET("/v1/partner/customers/{customer_id}", { params: { path: { customer_id: id } } });
  if (!c) return <DeskRefused error={error} />;
  return (
    <div className="flex flex-col gap-8 text-sm">
      <div className="flex items-center gap-4">
        <h1 className="text-2xl font-semibold">{c.full_name}</h1>
        {c.status !== "active" && <span className="rounded-lg bg-slate-200 px-2 py-0.5 text-xs">closed</span>}
        {c.status === "active" && (
          <Link href={`/desk/search?customer=${c.id}`} className="rounded-lg bg-slate-900 px-3 py-1.5 text-white">Search flights for {c.full_name}</Link>
        )}
      </div>

      <ActionForm action={updateCustomer} className="grid max-w-2xl grid-cols-2 gap-3">
        <input type="hidden" name="customer_id" value={c.id} />
        <Field label="Name"><input name="full_name" defaultValue={c.full_name} required minLength={2} className={inputClass} /></Field>
        <Field label="Status">
          <select name="status" defaultValue={c.status} className={inputClass}><option value="active">Active</option><option value="closed">Closed</option></select>
        </Field>
        <Field label="Email"><input name="email" type="email" defaultValue={c.email ?? ""} className={inputClass} /></Field>
        <Field label="Phone"><input name="phone" type="tel" defaultValue={c.phone ?? ""} className={inputClass} /></Field>
        <div className="col-span-2"><Field label="Notes (internal)"><textarea name="notes" rows={2} defaultValue={c.notes ?? ""} className={inputClass} /></Field></div>
        <div><Submit>Save</Submit></div>
      </ActionForm>

      <section className="max-w-4xl">
        <h2 className="mb-2 font-semibold">Saved travellers</h2>
        {c.travellers.length === 0 && <p className="text-slate-500">None yet. Passengers can be saved when booking.</p>}
        {c.travellers.map((t) => (
          <ActionForm key={t.id} action={removeTraveller} className="flex items-center gap-3 border-t py-1.5">
            <input type="hidden" name="customer_id" value={c.id} />
            <input type="hidden" name="traveller_id" value={t.id} />
            <span className="w-64">{t.title ? `${t.title.toUpperCase()} ` : ""}{t.given_name} {t.family_name}</span>
            <span className="w-28 text-slate-500">{t.date_of_birth ?? ""}</span>
            <span className="w-48 text-slate-500">{t.document_number_masked ? `passport ${t.document_number_masked}` : ""}{t.document_expiry ? ` exp ${t.document_expiry}` : ""}</span>
            <Submit tone="plain">Remove</Submit>
          </ActionForm>
        ))}
        <details className="mt-3 rounded-lg border p-3">
          <summary className="cursor-pointer">Add traveller</summary>
          <ActionForm action={addTraveller} className="mt-3 grid grid-cols-4 gap-2">
            <input type="hidden" name="customer_id" value={c.id} />
            <select name="title" defaultValue="" className={inputClass} aria-label="Title">
              <option value="">Title</option><option value="mr">Mr</option><option value="ms">Ms</option>
              <option value="mrs">Mrs</option><option value="mx">Mx</option><option value="dr">Dr</option>
            </select>
            <input name="given_name" required placeholder="Given names" aria-label="Given names" className={inputClass} />
            <input name="family_name" required placeholder="Family name" aria-label="Family name" className={inputClass} />
            <select name="gender" defaultValue="unspecified" className={inputClass} aria-label="Gender">
              <option value="unspecified">Gender</option><option value="female">Female</option><option value="male">Male</option>
            </select>
            <Field label="Date of birth"><input name="date_of_birth" type="date" className={inputClass} /></Field>
            <Field label="Passport no."><input name="document_number" className={inputClass} /></Field>
            <Field label="Passport expiry"><input name="document_expiry" type="date" className={inputClass} /></Field>
            <Field label="Nationality"><input name="nationality" maxLength={2} placeholder="GB" className={`${inputClass} uppercase`} /></Field>
            <div><Submit>Save traveller</Submit></div>
          </ActionForm>
        </details>
      </section>

      <section>
        <h2 className="mb-2 font-semibold">Bookings</h2>
        <BookingTable rows={c.bookings} />
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Quotes</h2>
        <QuoteTable rows={c.quotes} />
      </section>
    </div>
  );
}
