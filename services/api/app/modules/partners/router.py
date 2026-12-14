from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, Header, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.core import ratelimit
from app.core.auth import CurrentPrincipal
from app.core.config import get_settings
from app.core.context import get_request_info
from app.core.db import Uow
from app.core.errors import Forbidden, NotFound
from app.core.idempotency import run_idempotent
from app.core.permissions import require_permission
from app.modules.admin import service as admin_service
from app.modules.admin.schemas import RoleAssignmentCreate
from app.modules.partners import branding, documents, members, organisation, queries, service
from app.modules.partners.access import my_membership
from app.modules.partners.schemas import (
    ApplicationReceipt,
    Branch,
    BranchCreate,
    BranchUpdate,
    DocType,
    Document,
    DocumentReview,
    DownloadLink,
    Invitation,
    InvitationCreate,
    Member,
    MyPartner,
    PartnerApplication,
    PartnerCreate,
    PartnerDetail,
    PartnerProfileUpdate,
    PartnerSettings,
    PartnerSettingsUpdate,
    PartnerStatus,
    PartnerSummary,
    PartnerType,
    PartnerUpdate,
    Relationship,
    RelationshipCreate,
    TeamCreate,
    TeamUpdate,
    TransitionRequest,
)
from app.modules.resellers import service as reseller_service
from app.modules.resellers.schemas import ResellerTermsIn, ResellerTermsOut

MemberAction = Literal["deactivate", "reactivate"]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=255)]

# ------------------------------------------------------------------ public --
public_router = APIRouter(prefix="/v1", tags=["partners"])


@public_router.post("/partner-applications", status_code=202, response_model=ApplicationReceipt,
                     summary="Apply to become a B2B partner (anonymous, rate limited)")
async def apply(body: PartnerApplication, uow: Uow) -> ApplicationReceipt:
    ip = get_request_info().ip_address or "unknown"
    await ratelimit.enforce("partner-application", ip, limit=get_settings().partner_application_rate_limit,
                            window_seconds=3600)
    await service.submit_application(uow, body)
    return ApplicationReceipt()


# ------------------------------------------------------------------- staff --
admin_router = APIRouter(prefix="/v1/admin/partners", tags=["partners-admin"])


@admin_router.get("", response_model=list[PartnerSummary], summary="List partners")
async def list_partners(
    principal: CurrentPrincipal,
    uow: Uow,
    status: PartnerStatus | None = None,
    partner_type: PartnerType | None = None,
    q: str | None = Query(None, max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> list[PartnerSummary]:
    return await service.list_partners(uow, status=status, partner_type=partner_type, q=q, limit=limit, offset=offset)


@admin_router.post("", status_code=201, response_model=PartnerDetail,
                   summary="Create a partner (optionally inviting its owner at once)")
async def create_partner(body: PartnerCreate, request: Request, principal: CurrentPrincipal, uow: Uow,
                         idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, PartnerDetail]:
        return 201, await service.create_partner(uow, body)

    return await run_idempotent(uow, request, scope="POST /v1/admin/partners", payload=body, handler=handler)


@admin_router.get("/{partner_id}", response_model=PartnerDetail, summary="Partner detail")
async def get_partner(partner_id: UUID, principal: CurrentPrincipal, uow: Uow) -> PartnerDetail:
    return await service.detail(uow, partner_id)


@admin_router.patch("/{partner_id}", response_model=PartnerDetail, summary="Edit partner and profile fields")
async def update_partner(partner_id: UUID, body: PartnerUpdate, principal: CurrentPrincipal, uow: Uow) -> PartnerDetail:
    return await service.update_partner(uow, partner_id, body)


@admin_router.put("/{partner_id}/settings", response_model=PartnerSettings, summary="Replace partner settings")
async def put_settings(partner_id: UUID, body: PartnerSettingsUpdate, principal: CurrentPrincipal,
                       uow: Uow) -> PartnerSettings:
    return await service.update_settings(uow, partner_id, body)


@admin_router.post("/{partner_id}/transitions", response_model=PartnerDetail,
                   summary="Lifecycle: start_review, activate, reject, suspend, reinstate, close")
async def transition(partner_id: UUID, body: TransitionRequest, principal: CurrentPrincipal,
                     uow: Uow) -> PartnerDetail:
    return await service.transition(uow, partner_id, body)


@admin_router.post("/{partner_id}/documents/{document_id}/review", response_model=Document,
                   summary="Approve or reject a verification document")
async def review_document(partner_id: UUID, document_id: UUID, body: DocumentReview, principal: CurrentPrincipal,
                          uow: Uow) -> Document:
    return await documents.review(uow, partner_id, document_id, body)


@admin_router.get("/{partner_id}/documents/{document_id}/download", response_model=DownloadLink,
                  summary="Short-lived download link for a document")
async def admin_download(partner_id: UUID, document_id: UUID, principal: CurrentPrincipal, uow: Uow) -> DownloadLink:
    return await documents.download_link(uow, partner_id, document_id, as_member=None)


@admin_router.post("/{partner_id}/relationships", status_code=201, response_model=Relationship,
                   summary="Attach a downstream partner (sub-agent, sub-reseller, corporate client)")
async def add_relationship(partner_id: UUID, body: RelationshipCreate, principal: CurrentPrincipal,
                           uow: Uow) -> Relationship:
    return await service.add_relationship(uow, partner_id, body)


@admin_router.delete("/{partner_id}/relationships/{relationship_id}", status_code=204,
                     summary="Detach a downstream partner")
async def remove_relationship(partner_id: UUID, relationship_id: UUID, principal: CurrentPrincipal, uow: Uow) -> None:
    await service.remove_relationship(uow, partner_id, relationship_id)


@admin_router.get("/{partner_id}/relationships/{relationship_id}/terms", response_model=list[ResellerTermsOut],
                  summary="Reseller terms history for a relationship, newest first")
async def relationship_terms(partner_id: UUID, relationship_id: UUID, principal: CurrentPrincipal,
                             uow: Uow) -> list[ResellerTermsOut]:
    return await reseller_service.staff_terms_history(uow, partner_id, relationship_id)


@admin_router.put("/{partner_id}/relationships/{relationship_id}/terms", response_model=list[ResellerTermsOut],
                  summary="Set reseller terms on the parent partner's behalf (closes the current terms)")
async def set_relationship_terms(partner_id: UUID, relationship_id: UUID, body: ResellerTermsIn,
                                 principal: CurrentPrincipal, uow: Uow) -> list[ResellerTermsOut]:
    return await reseller_service.staff_set_terms(uow, partner_id, relationship_id, body)


@admin_router.post("/{partner_id}/invitations", status_code=201, response_model=Invitation,
                   summary="Invite a user to the partner (staff)")
async def admin_invite(partner_id: UUID, body: InvitationCreate, request: Request, principal: CurrentPrincipal,
                       uow: Uow, idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, Invitation]:
        await require_permission(uow, "partners.manage")
        return 201, await members.invite(uow, partner_id, body, as_staff=True)

    return await run_idempotent(uow, request, scope=f"POST /v1/admin/partners/{partner_id}/invitations",
                                payload=body, handler=handler)


@admin_router.post("/{partner_id}/invitations/{invitation_id}/resend", response_model=Invitation,
                   summary="Send a fresh invitation link")
async def admin_resend(partner_id: UUID, invitation_id: UUID, principal: CurrentPrincipal, uow: Uow) -> Invitation:
    await require_permission(uow, "partners.manage")
    return await members.resend(uow, partner_id, invitation_id, as_staff=True)


@admin_router.post("/{partner_id}/invitations/{invitation_id}/revoke", response_model=Invitation,
                   summary="Revoke a pending invitation")
async def admin_revoke(partner_id: UUID, invitation_id: UUID, principal: CurrentPrincipal, uow: Uow) -> Invitation:
    await require_permission(uow, "partners.manage")
    return await members.revoke(uow, partner_id, invitation_id, as_staff=True)


@admin_router.post("/{partner_id}/members/{user_id}/{action}", response_model=Member,
                   summary="Deactivate or reactivate a partner user (staff)")
async def admin_member_status(partner_id: UUID, user_id: UUID, action: MemberAction, principal: CurrentPrincipal,
                              uow: Uow) -> Member:
    await require_permission(uow, "partners.manage")
    return await members.set_member_status(uow, partner_id, user_id, active=action == "reactivate", as_staff=True)


# ----------------------------------------------------------------- partner --
portal_router = APIRouter(prefix="/v1/partner", tags=["partner-portal"])


@portal_router.get("", response_model=MyPartner, summary="My partner account, roles and onboarding checklist")
async def get_my_partner(principal: CurrentPrincipal, uow: Uow) -> MyPartner:
    m = await my_membership(uow, allow_invited=True)
    return await service.my_partner(uow, m)


@portal_router.post("/invitations/accept", response_model=MyPartner, summary="Accept my pending invitation")
async def accept_invitation(principal: CurrentPrincipal, uow: Uow) -> MyPartner:
    m = await members.accept(uow)
    return await service.my_partner(uow, m)


@portal_router.post("/invitations/decline", status_code=204, summary="Decline my pending invitation")
async def decline_invitation(principal: CurrentPrincipal, uow: Uow) -> None:
    await members.decline(uow)


@portal_router.patch("/profile", response_model=MyPartner, summary="Update my company profile")
async def update_profile(body: PartnerProfileUpdate, principal: CurrentPrincipal, uow: Uow) -> MyPartner:
    return await service.update_my_profile(uow, await my_membership(uow), body)


@portal_router.get("/documents", response_model=list[Document], summary="My verification documents")
async def list_documents(principal: CurrentPrincipal, uow: Uow) -> list[Document]:
    m = await my_membership(uow)
    async with uow.system():
        return await queries.documents(uow, m.partner_id)


@portal_router.post("/documents", status_code=201, response_model=Document,
                    summary="Upload a verification document (PDF, PNG or JPEG, up to 10 MB)")
async def upload_document(principal: CurrentPrincipal, uow: Uow, doc_type: Annotated[DocType, Form()],
                          file: Annotated[UploadFile, File()]) -> Document:
    m = await my_membership(uow)
    data = await file.read(documents.MAX_BYTES + 1)
    return await documents.upload(uow, m, doc_type=doc_type, file_name=file.filename, data=data)


@portal_router.get("/documents/{document_id}/download", response_model=DownloadLink,
                   summary="Short-lived download link for one of my documents")
async def my_download(document_id: UUID, principal: CurrentPrincipal, uow: Uow) -> DownloadLink:
    m = await my_membership(uow)
    return await documents.download_link(uow, m.partner_id, document_id, as_member=m)


@portal_router.get("/branding", response_model=branding.PartnerBrandingOut,
                   summary="My brand on customers' documents and emails, and whether I may use my own")
async def get_branding(principal: CurrentPrincipal, uow: Uow) -> branding.PartnerBrandingOut:
    return await branding.get_mine(uow, await my_membership(uow))


@portal_router.put("/branding", response_model=branding.PartnerBrandingOut,
                   summary="Set my brand (when allowed; organisation.manage)")
async def put_branding(body: branding.PartnerBrandingIn, principal: CurrentPrincipal,
                       uow: Uow) -> branding.PartnerBrandingOut:
    return await branding.update(uow, await my_membership(uow), body)


@portal_router.post("/branding/logo", response_model=branding.PartnerBrandingOut,
                    summary="Upload my logo (PNG, JPEG or WebP, up to 1 MB)")
async def upload_branding_logo(principal: CurrentPrincipal, uow: Uow,
                               file: Annotated[UploadFile, File()]) -> branding.PartnerBrandingOut:
    m = await my_membership(uow)
    return await branding.set_logo(uow, m, await file.read(branding.MAX_LOGO_BYTES + 1))


@portal_router.delete("/branding/logo", response_model=branding.PartnerBrandingOut, summary="Remove my logo")
async def delete_branding_logo(principal: CurrentPrincipal, uow: Uow) -> branding.PartnerBrandingOut:
    return await branding.remove_logo(uow, await my_membership(uow))


@portal_router.get("/organisation", response_model=list[Branch], summary="My branches and teams")
async def get_organisation(principal: CurrentPrincipal, uow: Uow) -> list[Branch]:
    m = await my_membership(uow)
    async with uow.system():
        return await queries.branches(uow, m.partner_id)


@portal_router.post("/branches", status_code=201, response_model=Branch, summary="Create a branch")
async def create_branch(body: BranchCreate, principal: CurrentPrincipal, uow: Uow) -> Branch:
    return await organisation.create_branch(uow, await my_membership(uow), body)


@portal_router.patch("/branches/{branch_id}", response_model=Branch, summary="Edit or close a branch")
async def update_branch(branch_id: UUID, body: BranchUpdate, principal: CurrentPrincipal, uow: Uow) -> Branch:
    return await organisation.update_branch(uow, await my_membership(uow), branch_id, body)


@portal_router.post("/branches/{branch_id}/teams", status_code=201, response_model=Branch,
                    summary="Create a team in a branch")
async def create_team(branch_id: UUID, body: TeamCreate, principal: CurrentPrincipal, uow: Uow) -> Branch:
    return await organisation.create_team(uow, await my_membership(uow), branch_id, body)


@portal_router.patch("/teams/{team_id}", response_model=Branch, summary="Edit or close a team")
async def update_team(team_id: UUID, body: TeamUpdate, principal: CurrentPrincipal, uow: Uow) -> Branch:
    return await organisation.update_team(uow, await my_membership(uow), team_id, body)


@portal_router.get("/users", response_model=list[Member], summary="Users of my partner account")
async def list_users(principal: CurrentPrincipal, uow: Uow) -> list[Member]:
    m = await my_membership(uow)
    await require_permission(uow, "users.read", "partner", m.partner_id)
    async with uow.system():
        return await queries.members(uow, m.partner_id)


@portal_router.get("/invitations", response_model=list[Invitation], summary="Invitations sent by my partner")
async def list_invitations(principal: CurrentPrincipal, uow: Uow) -> list[Invitation]:
    m = await my_membership(uow)
    await require_permission(uow, "users.manage", "partner", m.partner_id)
    async with uow.system():
        return await queries.invitations(uow, m.partner_id)


@portal_router.post("/invitations", status_code=201, response_model=Invitation, summary="Invite a colleague")
async def invite(body: InvitationCreate, request: Request, principal: CurrentPrincipal, uow: Uow,
                 idempotency_key: IdempotencyKey) -> JSONResponse:
    m = await my_membership(uow)

    async def handler() -> tuple[int, Invitation]:
        return 201, await members.invite(uow, m.partner_id, body, as_staff=False)

    return await run_idempotent(uow, request, scope="POST /v1/partner/invitations", payload=body, handler=handler)


@portal_router.post("/invitations/{invitation_id}/resend", response_model=Invitation,
                    summary="Send a fresh invitation link")
async def resend(invitation_id: UUID, principal: CurrentPrincipal, uow: Uow) -> Invitation:
    m = await my_membership(uow)
    return await members.resend(uow, m.partner_id, invitation_id, as_staff=False)


@portal_router.post("/invitations/{invitation_id}/revoke", response_model=Invitation,
                    summary="Revoke a pending invitation")
async def revoke(invitation_id: UUID, principal: CurrentPrincipal, uow: Uow) -> Invitation:
    m = await my_membership(uow)
    return await members.revoke(uow, m.partner_id, invitation_id, as_staff=False)


class RoleGrant(BaseModel):
    role_code: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    scope_type: Literal["partner", "branch", "team"] = "partner"
    scope_id: UUID | None = Field(None, description="Branch or team id; empty for the whole partner")


async def _colleague(uow: Uow, partner_id: UUID, user_id: UUID) -> Member:
    async with uow.system():
        found = next((u for u in await queries.members(uow, partner_id) if u.user_id == user_id), None)
    if found is None:
        raise NotFound("Colleague not found")
    return found


@portal_router.post("/users/{user_id}/roles", response_model=Member, summary="Give a colleague a role")
async def grant_role(user_id: UUID, body: RoleGrant, principal: CurrentPrincipal, uow: Uow) -> Member:
    m = await my_membership(uow)
    if user_id == m.user_id:
        raise Forbidden("You cannot change your own roles")
    await _colleague(uow, m.partner_id, user_id)
    # The shared service checks roles.assign at the scope, that the scope and role fit this partner, and that the
    # caller holds every permission of the role.
    await admin_service.assign_role(uow, RoleAssignmentCreate(
        user_id=user_id, role_code=body.role_code, scope_type=body.scope_type,
        scope_id=body.scope_id if body.scope_type != "partner" else m.partner_id))
    return await _colleague(uow, m.partner_id, user_id)


@portal_router.delete("/users/{user_id}/roles/{assignment_id}", response_model=Member,
                      summary="Take a role away from a colleague")
async def revoke_role(user_id: UUID, assignment_id: UUID, principal: CurrentPrincipal, uow: Uow) -> Member:
    m = await my_membership(uow)
    colleague = await _colleague(uow, m.partner_id, user_id)
    if not any(r.assignment_id == assignment_id for r in colleague.roles):
        raise NotFound("That role is not one of this colleague's roles here")
    await admin_service.revoke_role(uow, assignment_id)
    return await _colleague(uow, m.partner_id, user_id)


@portal_router.post("/users/{user_id}/{action}", response_model=Member,
                    summary="Deactivate or reactivate a colleague")
async def member_status(user_id: UUID, action: MemberAction, principal: CurrentPrincipal, uow: Uow) -> Member:
    m = await my_membership(uow)
    return await members.set_member_status(uow, m.partner_id, user_id, active=action == "reactivate", as_staff=False)

