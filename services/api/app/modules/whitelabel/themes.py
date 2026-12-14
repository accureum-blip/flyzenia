"""Website themes (docs/AGENCY_CRM.md, "Website themes").

The platform curates a library of themes: built-in ones (a homepage layout plus a style) and copies it makes from
them with other colours, fonts and shapes. New layouts need code. Platform staff choose which themes each agency
may use (all active ones by default); the agency picks one in My brand > Theme. Its logo, colours and text stay
when it switches, unless it asks for the theme's colours too.

Retired themes are no longer offered, but a brand that already uses one keeps it until it switches.
"""

import json
from typing import Any
from uuid import UUID

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.modules.whitelabel.schemas import (
    BrandThemes,
    PublicTheme,
    TenantThemes,
    ThemeChoice,
    ThemeCopyIn,
    ThemeOut,
    ThemeStyle,
    ThemeUpdate,
)

DEFAULT_CODE = "horizon-classic"

SQL = """
    select th.*,
           (select count(*) from public.tenant_theme_access a where a.theme_id = th.id)::int as agencies_allowed,
           (select count(*) from public.tenant_branding b where b.theme_id = th.id)::int as agencies_using
    from public.storefront_themes th
"""


def _style(raw: Any) -> ThemeStyle:
    return ThemeStyle(**(json.loads(raw) if isinstance(raw, str) else raw))


def _out(r: Any) -> ThemeOut:
    return ThemeOut(id=r.id, code=r.code, name=r.name, description=r.description, layout=r.layout,
                    style=_style(r.style), builtin=r.builtin, based_on=r.based_on, status=r.status,
                    agencies_allowed=r.agencies_allowed, agencies_using=r.agencies_using)


def public(code: str | None, name: str | None, layout: str | None, style: Any) -> PublicTheme | None:
    if not code or not layout:
        return None
    return PublicTheme(code=code, name=name or code, layout=layout, style=_style(style))  # type: ignore[arg-type]


# ------------------------------------------------------------------ library --
async def list_themes(uow: UnitOfWork) -> list[ThemeOut]:
    async with uow.system():
        rows = (await uow.execute(SQL + " order by th.status, th.sort, th.name")).all()
    return [_out(r) for r in rows]


async def _get(uow: UnitOfWork, theme_id: UUID) -> ThemeOut:
    async with uow.system():
        r = (await uow.execute(SQL + " where th.id = :id", {"id": theme_id})).first()
    if r is None:
        raise NotFound("Theme not found")
    return _out(r)


async def copy(uow: UnitOfWork, body: ThemeCopyIn) -> ThemeOut:
    assert uow.principal is not None
    src = await _get(uow, body.from_theme_id)
    style = {**src.style.model_dump(), **body.style.model_dump(exclude_none=True)}
    async with uow.system():
        if (await uow.execute("select 1 from public.storefront_themes where code = :c", {"c": body.code})).first():
            raise Conflict("A theme with that code exists", extra={"code": "theme_exists"})
        tid = (await uow.execute(
            """insert into public.storefront_themes (code, name, description, layout, style, builtin, based_on, sort,
                                                     created_by)
               values (:code, :name, :d, :layout, cast(:style as jsonb), false, :src,
                       (select coalesce(max(sort), 0) + 1 from public.storefront_themes), :by)
               returning id""",
            {"code": body.code, "name": body.name, "d": body.description, "layout": src.layout,
             "style": json.dumps(style), "src": src.id, "by": uow.principal.user_id})).scalar_one()
        if body.grant_all:
            await uow.execute(
                """insert into public.tenant_theme_access (tenant_id, theme_id, granted_by)
                   select tenant_id, :new, :by from public.tenant_theme_access where theme_id = :src""",
                {"new": tid, "src": src.id, "by": uow.principal.user_id})
    await audit.record(uow, action="theme.created", resource_type="storefront_theme", resource_id=tid,
                       after={"code": body.code, "from": src.code, "style": style, "grant_all": body.grant_all})
    return await _get(uow, tid)


async def update(uow: UnitOfWork, theme_id: UUID, body: ThemeUpdate) -> ThemeOut:
    before = await _get(uow, theme_id)
    changes: dict[str, Any] = body.model_dump(exclude_unset=True, exclude={"style"})
    if body.style is not None:
        if before.builtin:
            raise Unprocessable("Built-in themes keep their style; copy the theme to change it",
                                extra={"code": "builtin_style"})
        changes["style"] = json.dumps({**before.style.model_dump(), **body.style.model_dump(exclude_none=True)})
    if not changes:
        return before
    for key in ("name", "status"):
        if key in changes and changes[key] is None:
            changes.pop(key)
    if not changes:
        return before
    sets = ", ".join(f"{k} = cast(:{k} as jsonb)" if k == "style" else f"{k} = :{k}" for k in changes)
    async with uow.system():
        await uow.execute(f"update public.storefront_themes set {sets} where id = :id", {**changes, "id": theme_id})
    await audit.record(uow, action="theme.updated", resource_type="storefront_theme", resource_id=theme_id,
                       before={"name": before.name, "status": before.status}, after=changes)
    return await _get(uow, theme_id)


# ------------------------------------------------------------ agency access --
async def tenant_access(uow: UnitOfWork, tenant_id: UUID) -> TenantThemes:
    async with uow.system():
        ids = [r.theme_id for r in (await uow.execute(
            "select theme_id from public.tenant_theme_access where tenant_id = :t", {"t": tenant_id})).all()]
        current = (await uow.execute("select theme_id from public.tenant_branding where tenant_id = :t",
                                     {"t": tenant_id})).scalar()
    return TenantThemes(theme_ids=ids, current_theme_id=current)


async def grant(uow: UnitOfWork, tenant_id: UUID, theme_ids: list[UUID] | None, *, audit_it: bool = True
                ) -> TenantThemes:
    """Sets the themes a brand may use (None: every active theme). The theme the brand uses must stay allowed.
    A brand without a theme gets the first allowed one."""
    assert uow.principal is not None
    before = await tenant_access(uow, tenant_id)
    async with uow.system():
        if theme_ids is None:
            ids = [r.id for r in (await uow.execute(
                "select id from public.storefront_themes where status = 'active' order by sort")).all()]
        else:
            ids = list(dict.fromkeys(theme_ids))
            found = {r.id for r in (await uow.execute(
                "select id from public.storefront_themes where id = any(:ids)", {"ids": ids})).all()}
            if missing := [str(i) for i in ids if i not in found]:
                raise Unprocessable("Unknown theme", extra={"code": "unknown_theme", "themes": missing})
        if not ids:
            raise Unprocessable("Choose at least one theme", extra={"code": "no_themes"})
        if before.current_theme_id and before.current_theme_id not in ids:
            raise Conflict("The agency's website uses that theme; it must switch first",
                           extra={"code": "theme_in_use", "theme_id": str(before.current_theme_id)})
        await uow.execute("delete from public.tenant_theme_access where tenant_id = :t and theme_id <> all(:ids)",
                          {"t": tenant_id, "ids": ids})
        await uow.execute(
            """insert into public.tenant_theme_access (tenant_id, theme_id, granted_by)
               select :t, unnest(cast(:ids as uuid[])), :by on conflict do nothing""",
            {"t": tenant_id, "ids": ids, "by": uow.principal.user_id})
        if before.current_theme_id is None:
            await uow.execute(
                """update public.tenant_branding set theme_id = (
                     select th.id from public.storefront_themes th where th.id = any(:ids)
                     order by (th.code = :d) desc, (th.status = 'active') desc, th.sort limit 1)
                   where tenant_id = :t""", {"ids": ids, "d": DEFAULT_CODE, "t": tenant_id})
    after = await tenant_access(uow, tenant_id)
    if audit_it:
        await audit.record(uow, action="tenant.themes_changed", resource_type="tenant", resource_id=tenant_id,
                           tenant_id=tenant_id, before={"themes": [str(i) for i in before.theme_ids]},
                           after={"themes": [str(i) for i in after.theme_ids]})
    return after


# -------------------------------------------------------------------- brand --
async def brand_themes(uow: UnitOfWork, tenant_id: UUID) -> BrandThemes:
    async with uow.system():
        rows = (await uow.execute(
            SQL + """ where th.status = 'active' and exists (select 1 from public.tenant_theme_access a
                                                             where a.tenant_id = :t and a.theme_id = th.id)
                      order by th.sort, th.name""", {"t": tenant_id})).all()
        cur = (await uow.execute(
            SQL + " where th.id = (select theme_id from public.tenant_branding where tenant_id = :t)",
            {"t": tenant_id})).first()
    return BrandThemes(current=_out(cur) if cur else None, available=[_out(r) for r in rows])


async def choose(uow: UnitOfWork, tenant_id: UUID, body: ThemeChoice) -> BrandThemes:
    assert uow.principal is not None
    async with uow.system():
        th = (await uow.execute(
            """select th.code, th.style, th.status, b.theme_id as current
               from public.storefront_themes th
               join public.tenant_theme_access a on a.theme_id = th.id and a.tenant_id = :t
               join public.tenant_branding b on b.tenant_id = :t
               where th.id = :id""", {"t": tenant_id, "id": body.theme_id})).first()
        if th is None:
            raise Unprocessable("This theme is not available to your brand", extra={"code": "theme_not_allowed"})
        if th.status != "active" and th.current != body.theme_id:
            raise Unprocessable("This theme has been retired", extra={"code": "theme_retired"})
        style = _style(th.style)
        colours = ", primary_color = :p, accent_color = :a" if body.use_theme_colours else ""
        await uow.execute(
            f"update public.tenant_branding set theme_id = :id{colours}, updated_by = :by where tenant_id = :t",
            {"id": body.theme_id, "p": style.primary, "a": style.accent, "by": uow.principal.user_id,
             "t": tenant_id})
    await audit.record(uow, action="tenant.theme_changed", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, before={"theme_id": str(th.current) if th.current else None},
                       after={"theme": th.code, "use_theme_colours": body.use_theme_colours})
    return await brand_themes(uow, tenant_id)


async def preview(uow: UnitOfWork, tenant_id: UUID, code: str) -> PublicTheme | None:
    """A theme the brand may use, for previewing its website in that theme before switching."""
    async with uow.system():
        r = (await uow.execute(
            """select th.code, th.name, th.layout, th.style from public.storefront_themes th
               join public.tenant_theme_access a on a.theme_id = th.id and a.tenant_id = :t
               where th.code = :c and th.status = 'active'""", {"t": tenant_id, "c": code})).first()
    return public(r.code, r.name, r.layout, r.style) if r else None
