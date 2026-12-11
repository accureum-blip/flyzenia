import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { createBranch, createTeam, setBranchStatus, setTeamStatus } from "../company/actions";

export default function OrganisationPage() {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Branches & teams</h1>
      <Suspense fallback={<p className="text-slate-400">Loading…</p>}>
        <Organisation />
      </Suspense>
    </div>
  );
}

async function Organisation() {
  const api = await serverApi();
  const [{ data: p }, { data: branches }] = await Promise.all([api.GET("/v1/partner"), api.GET("/v1/partner/organisation")]);
  if (!p || !branches) return <p className="text-sm text-slate-600">This account does not belong to a partner.</p>;
  if (!p.settings.branches_enabled) {
    return <p className="text-sm text-slate-600">Branches are not enabled for your account. Ask your account manager if you need them.</p>;
  }
  const canEdit = p.can_manage_organisation;

  return (
    <>
      {branches.length === 0 && <p className="text-sm text-slate-500">No branches yet.</p>}
      <ul className="flex flex-col gap-4">
        {branches.map((b) => (
          <li key={b.id} className="rounded-lg border p-4">
            <div className="flex items-center gap-3">
              <span className="font-medium">{b.name}</span>
              {b.code && <span className="text-sm text-slate-500">{b.code}</span>}
              {b.status !== "active" && <span className="text-sm text-slate-500">closed</span>}
              {canEdit && (
                <ActionForm action={setBranchStatus}>
                  <input type="hidden" name="branch_id" value={b.id} />
                  <input type="hidden" name="status" value={b.status === "active" ? "closed" : "active"} />
                  <Submit tone="plain">{b.status === "active" ? "Close" : "Reopen"}</Submit>
                </ActionForm>
              )}
            </div>
            {p.settings.teams_enabled && (
              <div className="mt-2 flex flex-col gap-2 pl-4 text-sm">
                {b.teams.map((t) => (
                  <div key={t.id} className="flex items-center gap-3">
                    <span>{t.name}{t.status !== "active" && <span className="text-slate-500"> (closed)</span>}</span>
                    {canEdit && (
                      <ActionForm action={setTeamStatus}>
                        <input type="hidden" name="team_id" value={t.id} />
                        <input type="hidden" name="status" value={t.status === "active" ? "closed" : "active"} />
                        <Submit tone="plain">{t.status === "active" ? "Close" : "Reopen"}</Submit>
                      </ActionForm>
                    )}
                  </div>
                ))}
                {canEdit && b.status === "active" && (
                  <ActionForm action={createTeam} className="flex items-center gap-2">
                    <input type="hidden" name="branch_id" value={b.id} />
                    <input name="name" required minLength={2} placeholder="New team name" aria-label="New team name" className={inputClass} />
                    <Submit tone="plain">Add team</Submit>
                  </ActionForm>
                )}
              </div>
            )}
          </li>
        ))}
      </ul>
      {canEdit && (
        <section>
          <h2 className="mb-2 font-semibold">New branch</h2>
          <ActionForm action={createBranch} className="flex flex-wrap items-end gap-3">
            <Field label="Name"><input name="name" required minLength={2} className={inputClass} /></Field>
            <Field label="Code"><input name="code" maxLength={20} className={`${inputClass} w-24`} /></Field>
            <Field label="City"><input name="address_city" className={inputClass} /></Field>
            <Submit>Create branch</Submit>
          </ActionForm>
        </section>
      )}
    </>
  );
}
