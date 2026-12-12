import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Submit } from "@/components/action-form";
import { GrantRoleForm } from "@/components/grant-role-form";
import { InviteForm } from "@/components/invite-form";
import { ROLE_LABELS } from "@/components/partner-ui";
import { when } from "@/lib/format";
import { grantColleagueRole, invitationAction, invite, memberStatus, revokeColleagueRole } from "../actions";
import { requireMe } from "@/lib/session";

export default function ColleaguesPage() {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Colleagues</h1>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
        <Colleagues />
      </Suspense>
    </div>
  );
}

async function Colleagues() {
  const api = await serverApi();
  const [{ data: p }, { data: users }] = await Promise.all([api.GET("/v1/partner"), api.GET("/v1/partner/users")]);
  if (!p || !users) return <p className="text-sm text-red-600">You cannot view this account&apos;s users.</p>;
  const { data: invitations } = p.can_manage_users ? await api.GET("/v1/partner/invitations") : { data: [] };
  const { data: branches } = await api.GET("/v1/partner/organisation");
  const pending = (invitations ?? []).filter((i) => i.status === "pending");
  const me = await requireMe();

  return (
    <>
      <table className="text-sm">
        <thead><tr className="text-left text-slate-500"><th className="pr-4">Name</th><th className="pr-4">Email</th><th className="pr-4">Roles</th><th className="pr-4">Status</th><th className="pr-4">Since</th><th /></tr></thead>
        <tbody>
          {users.map((m) => (
            <tr key={m.user_id} className="border-t">
              <td className="py-1.5 pr-4">{m.full_name ?? "—"}{m.job_title && <span className="text-slate-500"> · {m.job_title}</span>}</td>
              <td className="pr-4">{m.email}</td>
              <td className="py-1.5 pr-4">
                <div className="flex flex-wrap items-center gap-1">
                  {m.roles.map((r) => {
                    const label = `${ROLE_LABELS[r.role_code] ?? r.role_code}${r.scope_type !== "partner" ? ` @ ${r.scope_name}` : ""}`;
                    const editable = p.can_manage_users && m.user_id !== me.id && m.status === "active";
                    return (
                      <span key={r.assignment_id} className="inline-flex items-center gap-1 rounded-md bg-indigo-50 px-1.5 py-0.5 text-xs text-indigo-700 ring-1 ring-indigo-200">
                        {label}
                        {editable && (
                          <ActionForm action={revokeColleagueRole} className="inline-flex">
                            <input type="hidden" name="user_id" value={m.user_id} />
                            <input type="hidden" name="assignment_id" value={r.assignment_id} />
                            <button title={`Remove ${label}`} aria-label={`Remove ${label}`} className="text-indigo-400 hover:text-red-600">×</button>
                          </ActionForm>
                        )}
                      </span>
                    );
                  })}
                </div>
                {p.can_manage_users && m.user_id !== me.id && m.status === "active" && (
                  <div className="mt-1.5">
                    <GrantRoleForm action={grantColleagueRole} userId={m.user_id} partnerType={p.partner_type} branches={branches ?? []} held={m.roles.map((r) => r.role_code)} />
                  </div>
                )}
              </td>
              <td className="pr-4">{m.status}</td>
              <td className="pr-4 text-slate-500">{when(m.activated_at ?? m.invited_at)}</td>
              <td>
                {p.can_manage_users && m.status !== "invited" && (
                  <ActionForm action={memberStatus}>
                    <input type="hidden" name="user_id" value={m.user_id} />
                    <input type="hidden" name="op" value={m.status === "active" ? "deactivate" : "reactivate"} />
                    <Submit tone="plain">{m.status === "active" ? "Deactivate" : "Reactivate"}</Submit>
                  </ActionForm>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {pending.length > 0 && (
        <section>
          <h2 className="mb-2 font-semibold">Pending invitations</h2>
          <ul className="flex flex-col gap-1 text-sm">
            {pending.map((i) => (
              <li key={i.id} className="flex items-center gap-3">
                <span>{i.email} — {ROLE_LABELS[i.role_code] ?? i.role_code}, sent {when(i.created_at)}</span>
                {(["resend", "revoke"] as const).map((op) => (
                  <ActionForm key={op} action={invitationAction}>
                    <input type="hidden" name="invitation_id" value={i.id} />
                    <input type="hidden" name="op" value={op} />
                    <Submit tone="plain">{op === "resend" ? "Resend" : "Revoke"}</Submit>
                  </ActionForm>
                ))}
              </li>
            ))}
          </ul>
        </section>
      )}

      {p.can_manage_users && (
        <section>
          <h2 className="mb-2 font-semibold">Invite a colleague</h2>
          <p className="mb-3 text-sm text-slate-600">You can only give roles whose permissions you hold yourself. Change an existing colleague&apos;s roles in the table above.</p>
          <InviteForm action={invite} partnerType={p.partner_type} branches={branches ?? []} actionKey={newActionKey()} />
        </section>
      )}
    </>
  );
}
