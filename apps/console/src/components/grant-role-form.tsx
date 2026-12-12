"use client";

import type { Schemas } from "@flyzenia/api-client";
import { useState } from "react";
import type { FormState } from "@/lib/forms";
import { ActionForm, inputClass, Submit } from "./action-form";
import { ROLE_LABELS, ROLES_BY_TYPE } from "./partner-ui";

interface Props {
  action: (state: FormState, form: FormData) => Promise<FormState>;
  userId: string;
  partnerType: string;
  branches: Schemas["Branch"][];
  held: string[];
}

/** Give an existing colleague another role; branch and team roles ask for the branch or team. */
export function GrantRoleForm({ action, userId, partnerType, branches, held }: Props) {
  const roles = (ROLES_BY_TYPE[partnerType] ?? []).filter((r) => r.scope !== "partner" || !held.includes(r.code));
  const [role, setRole] = useState(roles[0] ? `${roles[0].code}:${roles[0].scope}` : "");
  if (!roles.length) return null;
  const scope = role.split(":")[1];
  const activeBranches = branches.filter((b) => b.status === "active");
  const teams = activeBranches.flatMap((b) => b.teams.filter((t) => t.status === "active").map((t) => ({ ...t, branch: b.name })));
  return (
    <ActionForm action={action} className="flex flex-wrap items-center gap-2">
      <input type="hidden" name="user_id" value={userId} />
      <select name="role" value={role} onChange={(e) => setRole(e.target.value)} aria-label="Role to add" className={`${inputClass} py-1 text-xs`}>
        {roles.map((r) => (
          <option key={`${r.code}:${r.scope}`} value={`${r.code}:${r.scope}`}>{ROLE_LABELS[r.code] ?? r.code}{r.scope !== "partner" ? ` (${r.scope})` : ""}</option>
        ))}
      </select>
      {scope === "branch" && (
        <select name="branch_id" required aria-label="Branch" className={`${inputClass} py-1 text-xs`}>
          {activeBranches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
      )}
      {scope === "team" && (
        <select name="team_id" required aria-label="Team" className={`${inputClass} py-1 text-xs`}>
          {teams.map((t) => <option key={t.id} value={t.id}>{t.branch} / {t.name}</option>)}
        </select>
      )}
      <Submit tone="plain">Add role</Submit>
    </ActionForm>
  );
}
