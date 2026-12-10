"use client";

import type { Schemas } from "@flyzenia/api-client";
import { useState } from "react";
import type { FormState } from "@/lib/forms";
import { ActionForm, Field, inputClass, Submit } from "./action-form";
import { ROLE_LABELS, ROLES_BY_TYPE } from "./partner-ui";

interface Props {
  action: (state: FormState, form: FormData) => Promise<FormState>;
  partnerType: string;
  branches: Schemas["Branch"][];
  actionKey: string;
  partnerId?: string;
}

/** Invite a user with one role. Branch/team roles ask for the branch or team. */
export function InviteForm({ action, partnerType, branches, actionKey, partnerId }: Props) {
  const roles = ROLES_BY_TYPE[partnerType] ?? [];
  const [role, setRole] = useState(`${roles[0]?.code}:${roles[0]?.scope}`);
  const scope = role.split(":")[1];
  const activeBranches = branches.filter((b) => b.status === "active");
  const teams = activeBranches.flatMap((b) => b.teams.filter((t) => t.status === "active").map((t) => ({ ...t, branch: b.name })));
  return (
    <ActionForm action={action} className="grid max-w-3xl grid-cols-3 items-end gap-3">
      {partnerId && <input type="hidden" name="partner_id" value={partnerId} />}
      <input type="hidden" name="action_key" value={actionKey} />
      <Field label="Email"><input name="email" type="email" required className={inputClass} /></Field>
      <Field label="Full name"><input name="full_name" required minLength={2} className={inputClass} /></Field>
      <Field label="Job title"><input name="job_title" className={inputClass} /></Field>
      <Field label="Role">
        <select name="role" value={role} onChange={(e) => setRole(e.target.value)} className={inputClass}>
          {roles.map((r) => (
            <option key={r.code} value={`${r.code}:${r.scope}`}>{ROLE_LABELS[r.code] ?? r.code}{r.scope !== "partner" ? ` (${r.scope})` : ""}</option>
          ))}
        </select>
      </Field>
      {scope === "branch" && (
        <Field label="Branch">
          <select name="branch_id" required className={inputClass}>
            {activeBranches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        </Field>
      )}
      {scope === "team" && (
        <Field label="Team">
          <select name="team_id" required className={inputClass}>
            {teams.map((t) => <option key={t.id} value={t.id}>{t.branch} / {t.name}</option>)}
          </select>
        </Field>
      )}
      <div><Submit>Send invitation</Submit></div>
    </ActionForm>
  );
}
