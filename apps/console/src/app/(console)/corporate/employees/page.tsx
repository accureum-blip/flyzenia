import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Submit } from "@/components/action-form";
import { Loading, one, type Query } from "../../desk/ui";
import { addEmployee } from "../actions";
import { NotCorporate } from "../ui";
import { EmployeeFields } from "./form";

export default function EmployeesPage({ searchParams }: PageProps<"/corporate/employees">) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Employees</h1>
      <Suspense fallback={<Loading />}><Employees searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function Employees({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const search = one(q, "q");
  const inactive = one(q, "inactive") === "1";
  const api = await serverApi();
  const [{ data, error }, { data: setup }] = await Promise.all([
    api.GET("/v1/corporate/employees", { params: { query: { q: search ?? null, include_inactive: inactive } } }),
    api.GET("/v1/corporate/setup"),
  ]);
  if (!data) return <NotCorporate error={error} />;
  return (
    <div className="flex flex-col gap-6 text-sm">
      <form className="flex gap-2">
        <input name="q" defaultValue={search} placeholder="Name or email" aria-label="Search employees" className="rounded-lg border px-2 py-1.5" />
        <label className="flex items-center gap-1"><input type="checkbox" name="inactive" value="1" defaultChecked={inactive} /> include inactive</label>
        <button className="rounded-lg border px-3 py-1.5">Search</button>
      </form>
      {data.length === 0 ? <p className="text-slate-500">No employees.</p> : (
        <table>
          <thead>
            <tr className="text-left text-slate-500">
              <th className="pr-4">Name</th><th className="pr-4">Email</th><th className="pr-4">Department</th><th className="pr-4">Cost centre</th>
              <th className="pr-4">Policy</th><th className="pr-4">Manager</th><th className="pr-4">Passport</th><th className="pr-4">Console user</th><th>Status</th>
            </tr>
          </thead>
          <tbody>
            {data.map((e) => (
              <tr key={e.id} className="border-t">
                <td className="py-1.5 pr-4"><Link href={`/corporate/employees/${e.id}`} className="font-medium text-indigo-600 hover:underline">{e.given_name} {e.family_name}</Link></td>
                <td className="pr-4">{e.email}</td>
                <td className="pr-4">{e.department_name ?? "—"}</td>
                <td className="pr-4">{e.cost_centre_code ?? "—"}</td>
                <td className="pr-4">{e.policy_name ?? "—"}</td>
                <td className="pr-4">{e.manager_name ?? "—"}</td>
                <td className="pr-4">{e.document_number_masked ?? <span className="text-amber-700">missing</span>}</td>
                <td className="pr-4">{e.user_id ? "linked" : "—"}</td>
                <td>{e.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {setup?.can_manage && (
        <details className="max-w-4xl rounded-lg border p-3">
          <summary className="cursor-pointer font-medium">Add an employee</summary>
          <p className="mt-2 text-slate-500">
            If a colleague with this email can sign in to the console, they are linked and can book for themselves.
            Invite colleagues from <Link href="/company/users" className="font-medium text-indigo-600 hover:underline">Colleagues</Link>.
          </p>
          <ActionForm action={addEmployee} className="mt-3 grid grid-cols-3 gap-3">
            <EmployeeFields setup={setup} employees={data} />
            <div className="col-span-3"><Submit>Add employee</Submit></div>
          </ActionForm>
        </details>
      )}
    </div>
  );
}
