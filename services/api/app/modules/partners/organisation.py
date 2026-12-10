"""Branches and teams inside a partner (blueprint §5). Managed by the partner itself
(organisation.manage), and only when enabled in the partner's settings."""

import json
from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.permissions import require_permission
from app.modules.partners import queries
from app.modules.partners.access import Membership
from app.modules.partners.schemas import Branch, BranchCreate, BranchUpdate, TeamCreate, TeamUpdate


async def _authorise(uow: UnitOfWork, m: Membership, *, teams: bool = False) -> None:
    await require_permission(uow, "organisation.manage", "partner", m.partner_id)
    async with uow.system():
        settings = await queries.settings(uow, m.partner_id)
    if not settings.branches_enabled:
        raise Unprocessable("Branches are not enabled for your account")
    if teams and not settings.teams_enabled:
        raise Unprocessable("Teams are not enabled for your account")


async def _branch(uow: UnitOfWork, partner_id: UUID, branch_id: UUID) -> Branch:
    branch = next((b for b in await queries.branches(uow, partner_id) if b.id == branch_id), None)
    if branch is None:
        raise NotFound("Branch not found")
    return branch


async def create_branch(uow: UnitOfWork, m: Membership, data: BranchCreate) -> Branch:
    await _authorise(uow, m)
    async with uow.system():
        if (await uow.execute("select 1 from public.b2b_branches where partner_id = :p and lower(name) = lower(:n)",
                              {"p": m.partner_id, "n": data.name})).first():
            raise Conflict("A branch with that name already exists")
        branch_id = (await uow.execute(
            """insert into public.b2b_branches (organisation_id, partner_id, name, code, address)
               select o.id, o.partner_id, :n, :c, cast(:a as jsonb) from public.b2b_organisations o
               where o.partner_id = :p returning id""",
            {"p": m.partner_id, "n": data.name, "c": data.code, "a": data.address.model_dump_json()})).scalar_one()
        branch = await _branch(uow, m.partner_id, branch_id)
    await audit.record(uow, action="partner.branch_created", resource_type="partner", resource_id=m.partner_id,
                       tenant_id=m.tenant_id, after=branch.model_dump(mode="json"))
    return branch


async def update_branch(uow: UnitOfWork, m: Membership, branch_id: UUID, data: BranchUpdate) -> Branch:
    await _authorise(uow, m)
    changes: dict[str, Any] = data.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is None:
        raise Unprocessable("name cannot be cleared")
    async with uow.system():
        before = await _branch(uow, m.partner_id, branch_id)
        if changes.get("status") == "closed" and any(t.status == "active" for t in before.teams):
            raise Conflict("Close the branch's teams first")
        if "name" in changes and (await uow.execute(
                "select 1 from public.b2b_branches where partner_id = :p and lower(name) = lower(:n) and id <> :id",
                {"p": m.partner_id, "n": changes["name"], "id": branch_id})).first():
            raise Conflict("A branch with that name already exists")
        if changes:
            if "address" in changes:
                changes["address"] = json.dumps(changes["address"] or {})
            sets = ", ".join(
                {"address": "address = cast(:address as jsonb)",
                 "status": "status = cast(:status as public.record_status)"}.get(k, f"{k} = :{k}") for k in changes)
            await uow.execute(f"update public.b2b_branches set {sets} where id = :id",
                              {**changes, "id": branch_id})
        after = await _branch(uow, m.partner_id, branch_id)
    await audit.record(uow, action="partner.branch_updated", resource_type="partner", resource_id=m.partner_id,
                       tenant_id=m.tenant_id, before=before.model_dump(mode="json"),
                       after=after.model_dump(mode="json"))
    return after


async def create_team(uow: UnitOfWork, m: Membership, branch_id: UUID, data: TeamCreate) -> Branch:
    await _authorise(uow, m, teams=True)
    async with uow.system():
        branch = await _branch(uow, m.partner_id, branch_id)
        if branch.status != "active":
            raise Conflict("The branch is inactive")
        if any(t.name.lower() == data.name.lower() for t in branch.teams):
            raise Conflict("A team with that name already exists in this branch")
        await uow.execute("insert into public.b2b_teams (branch_id, partner_id, name) values (:b, :p, :n)",
                          {"b": branch_id, "p": m.partner_id, "n": data.name})
        branch = await _branch(uow, m.partner_id, branch_id)
    await audit.record(uow, action="partner.team_created", resource_type="partner", resource_id=m.partner_id,
                       tenant_id=m.tenant_id, after={"branch_id": str(branch_id), "name": data.name})
    return branch


async def update_team(uow: UnitOfWork, m: Membership, team_id: UUID, data: TeamUpdate) -> Branch:
    await _authorise(uow, m, teams=True)
    changes: dict[str, Any] = data.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is None:
        raise Unprocessable("name cannot be cleared")
    async with uow.system():
        team = (await uow.execute("select branch_id, name, status::text as status from public.b2b_teams "
                                  "where id = :id and partner_id = :p", {"id": team_id, "p": m.partner_id})).first()
        if team is None:
            raise NotFound("Team not found")
        if "name" in changes and (await uow.execute(
                "select 1 from public.b2b_teams where branch_id = :b and lower(name) = lower(:n) and id <> :id",
                {"b": team.branch_id, "n": changes["name"], "id": team_id})).first():
            raise Conflict("A team with that name already exists in this branch")
        if changes:
            sets = ", ".join("status = cast(:status as public.record_status)" if k == "status" else f"{k} = :{k}"
                             for k in changes)
            await uow.execute(f"update public.b2b_teams set {sets} where id = :id",
                              {**changes, "id": team_id})
        branch = await _branch(uow, m.partner_id, team.branch_id)
    await audit.record(uow, action="partner.team_updated", resource_type="partner", resource_id=m.partner_id,
                       tenant_id=m.tenant_id,
                       before={"team_id": str(team_id), "name": team.name, "status": team.status}, after=changes)
    return branch
