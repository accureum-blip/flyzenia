import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { Loading, Row } from "../../../desk/ui";
import { editEmployee } from "../../actions";
import { EmployeeFields } from "../form";

export default function EmployeePage({ params }: PageProps<"/corporate/employees/[id]">) {
  return <Suspense fallback={<Loading />}><Employee params={params} /></Suspense>;
}

async function Employee({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const [{ data: e }, { data: setup }, { data: all }] = await Promise.all([
    api.GET("/v1/corporate/employees/{employee_id}", { params: { path: { employee_id: id } } }),
    api.GET("/v1/corporate/setup"),
    api.GET("/v1/corporate/employees"),
  ]);
  if (!e) return <p className="text-sm">Employee not found. <Link href="/corporate/employees" className="underline">Back</Link></p>;
  return (
    <div className="flex flex-col gap-6 text-sm">
      <h1 className="text-2xl font-semibold">{e.given_name} {e.family_name}</h1>
      <dl className="grid max-w-2xl grid-cols-[10rem_1fr] gap-y-1">
        <Row label="Email">{e.email}</Row>
        <Row label="Department">{e.department_name ?? "—"}</Row>
        <Row label="Cost centre">{e.cost_centre_code ?? "—"}</Row>
        <Row label="Travel policy">{e.policy_name ?? "—"}</Row>
        <Row label="Line manager">{e.manager_name ?? "—"}</Row>
        <Row label="Passport">{e.document_number_masked ?? "—"}{e.document_expiry ? ` · expires ${e.document_expiry}` : ""}</Row>
        <Row label="Console user">{e.user_id ? "linked: can book for themselves" : "not linked"}</Row>
        <Row label="Status">{e.status}</Row>
      </dl>
      {setup?.can_manage && (
        <section className="max-w-4xl">
          <h2 className="mb-3 font-semibold">Edit</h2>
          <ActionForm action={editEmployee} className="grid grid-cols-3 gap-3">
            <input type="hidden" name="employee_id" value={e.id} />
            <EmployeeFields setup={setup} employees={all ?? []} e={e} />
            <Field label="Status">
              <select name="status" defaultValue={e.status} className={inputClass}>
                <option value="active">Active</option><option value="inactive">Inactive (can&apos;t travel)</option>
              </select>
            </Field>
            <div className="col-span-3"><Submit>Save</Submit></div>
          </ActionForm>
        </section>
      )}
    </div>
  );
}
