"""Partner branding: an agency's own name, logo, colour and contact details on its customers' documents and emails
and in the partner portal.

Who may brand itself: a partner signed up directly with the platform may; a partner a distributor created may only
when that distributor allows it (b2b_partner_relationships.allow_own_branding). A partner that may not, or has not
set a brand, shows the nearest partner above it that has one; with none, the platform's brand.
"""

from dataclasses import dataclass
from typing import Annotated, Any
from urllib.parse import quote
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator

from app.core import audit
from app.core.config import get_settings
from app.core.db import UnitOfWork
from app.core.errors import Forbidden, NotFound, Unprocessable
from app.core.permissions import require_permission
from app.core.supabase_admin import storage_delete, storage_upload
from app.modules.partners.access import Membership
from app.modules.whitelabel.brands import BUCKET, MAX_LOGO_BYTES, sniff_image

HEX = r"^#[0-9a-fA-F]{6}$"
EmailText = Annotated[str, Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]


class PartnerBrandingIn(BaseModel):
    display_name: str = Field(min_length=2, max_length=120, description="Name shown to your customers")
    primary_color: str = Field("#0f172a", pattern=HEX)
    support_email: EmailText | None = None
    support_phone: str | None = Field(None, max_length=40)
    footer_text: str | None = Field(None, max_length=300, description="Company details printed at the bottom")

    @field_validator("primary_color")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class ShownBrand(BaseModel):
    source: str = Field(description="own, upstream (a partner above yours) or platform")
    name: str
    logo_url: str | None
    primary_color: str


class PartnerBrandingOut(BaseModel):
    allowed: bool = Field(description="You may use your own brand")
    allowed_reason: str
    can_manage: bool
    display_name: str | None
    logo_url: str | None
    primary_color: str | None
    support_email: str | None
    support_phone: str | None
    footer_text: str | None
    shown: ShownBrand = Field(description="What your customers see now")


@dataclass(frozen=True)
class EffectiveBrand:
    partner_id: UUID
    name: str
    logo_path: str | None
    color: str
    support_email: str | None
    support_phone: str | None
    footer: str | None


def logo_url(path: str | None) -> str | None:
    if not path:
        return None
    return f"{get_settings().supabase_url.rstrip('/')}/storage/v1/object/public/{BUCKET}/{quote(path)}"


# The partner and the partners above it, each with whether it may brand itself (no parent: yes).
CHAIN_SQL = """
    with recursive chain(partner_id, depth) as (
        select cast(:p as uuid), 0
      union all
        select r.parent_partner_id, chain.depth + 1
        from chain join public.b2b_partner_relationships r on r.child_partner_id = chain.partner_id
        where chain.depth < 10
    )
    select chain.partner_id, chain.depth,
           coalesce((select r.allow_own_branding from public.b2b_partner_relationships r
                      where r.child_partner_id = chain.partner_id), true) as allowed,
           b.display_name, b.logo_path, b.primary_color, b.support_email, b.support_phone, b.footer_text
    from chain left join public.b2b_partner_branding b on b.partner_id = chain.partner_id
    order by chain.depth
"""


async def _chain(uow: UnitOfWork, partner_id: UUID) -> list[Any]:
    async with uow.system():
        return list((await uow.execute(CHAIN_SQL, {"p": partner_id})).all())


async def effective(uow: UnitOfWork, partner_id: UUID) -> EffectiveBrand | None:
    """The brand on this partner's customer documents and emails; None means the platform's."""
    for r in await _chain(uow, partner_id):
        if r.allowed and r.display_name:
            return EffectiveBrand(partner_id=r.partner_id, name=r.display_name, logo_path=r.logo_path,
                                  color=r.primary_color, support_email=r.support_email,
                                  support_phone=r.support_phone, footer=r.footer_text)
    return None


async def _view(uow: UnitOfWork, m: Membership) -> PartnerBrandingOut:
    chain = await _chain(uow, m.partner_id)
    me = chain[0]
    has_parent = len(chain) > 1
    reason = ("You signed up directly with the platform" if not has_parent
              else "Your distributor allows your own brand" if me.allowed
              else "Your distributor has not allowed your own brand; your customers see theirs")
    brand = await effective(uow, m.partner_id)
    if brand is None:
        async with uow.system():
            platform = (await uow.execute(
                """select coalesce(b.display_name, t.name) as name, b.logo_path,
                          coalesce(b.primary_color, '#0f172a') as color
                   from public.tenants t left join public.tenant_branding b on b.tenant_id = t.id
                   where t.id = :t""", {"t": m.tenant_id})).one()
        shown = ShownBrand(source="platform", name=platform.name, logo_url=logo_url(platform.logo_path),
                           primary_color=platform.color)
    else:
        shown = ShownBrand(source="own" if brand.partner_id == m.partner_id else "upstream", name=brand.name,
                           logo_url=logo_url(brand.logo_path), primary_color=brand.color)
    can_manage = m.status == "active" and await uow.has_permission("organisation.manage", "partner", m.partner_id)
    return PartnerBrandingOut(
        allowed=bool(me.allowed), allowed_reason=reason, can_manage=can_manage, display_name=me.display_name,
        logo_url=logo_url(me.logo_path), primary_color=me.primary_color, support_email=me.support_email,
        support_phone=me.support_phone, footer_text=me.footer_text, shown=shown)


async def get_mine(uow: UnitOfWork, m: Membership) -> PartnerBrandingOut:
    return await _view(uow, m)


async def _authorise(uow: UnitOfWork, m: Membership) -> None:
    await require_permission(uow, "organisation.manage", "partner", m.partner_id)
    if not (await _chain(uow, m.partner_id))[0].allowed:
        raise Forbidden("Your distributor has not allowed your own brand", extra={"code": "branding_not_allowed"})


async def update(uow: UnitOfWork, m: Membership, body: PartnerBrandingIn) -> PartnerBrandingOut:
    await _authorise(uow, m)
    assert uow.principal is not None
    values = body.model_dump()
    async with uow.system():
        before = (await uow.execute("select * from public.b2b_partner_branding where partner_id = :p",
                                    {"p": m.partner_id})).first()
        await uow.execute(
            """insert into public.b2b_partner_branding (partner_id, display_name, primary_color, support_email,
                                                       support_phone, footer_text, updated_by)
               values (:p, :display_name, :primary_color, :support_email, :support_phone, :footer_text, :by)
               on conflict (partner_id) do update set display_name = excluded.display_name,
                 primary_color = excluded.primary_color, support_email = excluded.support_email,
                 support_phone = excluded.support_phone, footer_text = excluded.footer_text,
                 updated_by = excluded.updated_by""",
            {"p": m.partner_id, "by": uow.principal.user_id, **values})
    await audit.record(uow, action="partner.branding_updated", resource_type="partner", resource_id=m.partner_id,
                       tenant_id=m.tenant_id,
                       before={k: getattr(before, k) for k in values} if before else None, after=values)
    return await _view(uow, m)


async def set_logo(uow: UnitOfWork, m: Membership, data: bytes) -> PartnerBrandingOut:
    await _authorise(uow, m)
    if not data:
        raise Unprocessable("The file is empty")
    if len(data) > MAX_LOGO_BYTES:
        raise Unprocessable("Logos can be at most 1 MB", extra={"code": "file_too_large"})
    content_type, ext = sniff_image(data)
    async with uow.system():
        old = (await uow.execute("select logo_path from public.b2b_partner_branding where partner_id = :p",
                                 {"p": m.partner_id})).first()
    if old is None:
        raise Unprocessable("Save your brand name first", extra={"code": "branding_missing"})
    path = f"partners/{m.partner_id}/logo-{uuid4().hex[:12]}.{ext}"
    await storage_upload(BUCKET, path, data, content_type)
    async with uow.system():
        await uow.execute("update public.b2b_partner_branding set logo_path = :path where partner_id = :p",
                          {"p": m.partner_id, "path": path})
    if old.logo_path:
        await storage_delete(BUCKET, old.logo_path)
    await audit.record(uow, action="partner.logo_updated", resource_type="partner", resource_id=m.partner_id,
                       tenant_id=m.tenant_id, after={"logo_path": path})
    return await _view(uow, m)


async def remove_logo(uow: UnitOfWork, m: Membership) -> PartnerBrandingOut:
    await require_permission(uow, "organisation.manage", "partner", m.partner_id)
    async with uow.system():
        old = (await uow.execute(
            """update public.b2b_partner_branding n set logo_path = null
               from public.b2b_partner_branding o where n.partner_id = :p and o.partner_id = n.partner_id
               returning o.logo_path as old_path""", {"p": m.partner_id})).first()
    if old is None:
        raise NotFound("No brand is set")
    if old.old_path:
        await storage_delete(BUCKET, old.old_path)
        await audit.record(uow, action="partner.logo_removed", resource_type="partner", resource_id=m.partner_id,
                           tenant_id=m.tenant_id)
    return await _view(uow, m)
