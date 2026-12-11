import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { permissionCodes, requireMe } from "@/lib/session";
import { Loading, type Query } from "../../desk/ui";
import { inviteUser, setUserStatus } from "../actions";
import { BrandHeader, brandContext, Hidden, Refused } from "../ui";

const ROLE: Record<string, string> = { tenant_admin: "Administrator", tenant_staff: "Staff (bookings, customers, reports)" };

export default function UsersPage({ searchParams }: PageProps<"/brand/users">) {
  return <Suspense fallback={<Loading />}><Users searchParams={searchParams} /></Suspense>;
}

async function Users({ searchParams }: { searchParams: Promise<Query> }) {
  const { tenantId, suffix } = await brandContext(await searchParams);
  const api = await serverApi();
  const [me, { data: b, error }, { data: users }] = await Promise.all([
    requireMe(),
    api.GET("/v1/tenants/{tenant_id}", { params: { path: { tenant_id: tenantId } } }),
    api.GET("/v1/tenants/{tenant_id}/users", { params: { path: { tenant_id: tenantId } } }),
  ]);
  if (!b) return <Refused error={error} />;
  const canManage = permissionCodes(me).includes("users.manage") || permissionCodes(me).includes("tenants.manage");
  return (
    <div className="flex flex-col gap-6 text-sm">
      <BrandHeader brand={b} suffix={suffix} active="/brand/users" />
      {canManage && (
        <ActionForm action={inviteUser} className="flex flex-wrap items-end gap-3">
          <Hidden tenantId={b.id} />
          <input type="hidden" name="action_key" value={newActionKey()} />
          <Field label="Name"><input name="full_name" required minLength={2} className={inputClass} /></Field>
          <Field label="Email"><input name="email" type="email" required className={`${inputClass} w-64`} /></Field>
          <Field label="Role">
            <select name="role_code" className={inputClass}>
              {Object.entries(ROLE).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
            </select>
          </Field>
          <Submit>Send invitation</Submit>
        </ActionForm>
      )}
      <table>
        <thead><tr className="text-left text-slate-500"><th className="pr-4">Name</th><th className="pr-4">Email</th><th className="pr-4">Role</th><th className="pr-4">Status</th><th className="pr-4">Last sign-in</th><th></th></tr></thead>
        <tbody>
          {(users ?? []).map((u) => (
            <tr key={u.user_id} className="border-t">
              <td className="py-1.5 pr-4">{u.full_name ?? "—"}</td>
              <td className="pr-4">{u.email}</td>
              <td className="pr-4">{u.roles.map((r) => ROLE[r]?.split(" (")[0] ?? r).join(", ")}</td>
              <td className={`pr-4 ${u.status === "suspended" ? "text-red-700" : ""}`}>{u.status}</td>
              <td className="pr-4 text-slate-500">{when(u.last_sign_in_at)}</td>
              <td>
                {canManage && u.user_id !== me.id && (
                  <ActionForm action={setUserStatus}>
                    <Hidden tenantId={b.id} />
                    <input type="hidden" name="user_id" value={u.user_id} />
                    <input type="hidden" name="active" value={u.status === "suspended" ? "true" : "false"} />
                    <Submit tone={u.status === "suspended" ? "plain" : "danger"}>{u.status === "suspended" ? "Reactivate" : "Suspend"}</Submit>
                  </ActionForm>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
