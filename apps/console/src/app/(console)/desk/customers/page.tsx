import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import { connection } from "next/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { createCustomer } from "../actions";
import { DeskRefused, Loading, one, type Query } from "../ui";

export default function CustomersPage({ searchParams }: PageProps<"/desk/customers">) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Customers</h1>
      <form className="flex gap-3 text-sm">
        <input name="q" placeholder="Name, email or phone" className="w-72 rounded-lg border px-3 py-1.5" />
        <button className="rounded-lg bg-slate-900 px-3 py-1.5 text-white">Search</button>
      </form>
      <Suspense fallback={<Loading />}><List searchParams={searchParams} /></Suspense>
      <details className="max-w-2xl rounded-lg border p-3">
        <summary className="cursor-pointer text-sm font-medium">New customer</summary>
        <Suspense><NewCustomer /></Suspense>
      </details>
    </div>
  );
}

async function NewCustomer() {
  await connection(); // a fresh idempotency key per page view
  return (
    <ActionForm action={createCustomer} className="mt-3 grid grid-cols-2 gap-3">
      <input type="hidden" name="action_key" value={newActionKey()} />
      <Field label="Name"><input name="full_name" required minLength={2} className={inputClass} /></Field>
      <Field label="Type">
        <select name="customer_type" className={inputClass}><option value="individual">Individual</option><option value="company">Company</option></select>
      </Field>
      <Field label="Email"><input name="email" type="email" className={inputClass} /></Field>
      <Field label="Phone"><input name="phone" type="tel" className={inputClass} /></Field>
      <div className="col-span-2"><Field label="Notes"><textarea name="notes" rows={2} className={inputClass} /></Field></div>
      <div><Submit>Create customer</Submit></div>
    </ActionForm>
  );
}

async function List({ searchParams }: { searchParams: Promise<Query> }) {
  const q = one(await searchParams, "q");
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/partner/customers", { params: { query: { q: q ?? null, limit: 200 } } });
  if (!data) return <DeskRefused error={error} />;
  if (!data.length) return <p className="text-sm text-slate-500">{q ? "No customers match." : "No customers yet."}</p>;
  return (
    <table className="text-sm">
      <thead>
        <tr className="text-left text-slate-500">
          <th className="pr-4">Name</th><th className="pr-4">Email</th><th className="pr-4">Phone</th>
          <th className="pr-4">Travellers</th><th className="pr-4">Bookings</th><th className="pr-4">Added by</th><th>Created</th>
        </tr>
      </thead>
      <tbody>
        {data.map((c) => (
          <tr key={c.id} className={`border-t ${c.status === "active" ? "" : "text-slate-400"}`}>
            <td className="py-1.5 pr-4"><Link href={`/desk/customers/${c.id}`} className="font-medium text-indigo-600 hover:underline">{c.full_name}</Link>
              {c.customer_type === "company" ? " (company)" : ""}{c.status === "active" ? "" : " · closed"}</td>
            <td className="pr-4">{c.email}</td>
            <td className="pr-4">{c.phone}</td>
            <td className="pr-4">{c.traveller_count}</td>
            <td className="pr-4">{c.booking_count}</td>
            <td className="pr-4">{c.created_by_name}</td>
            <td className="text-slate-500">{when(c.created_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
