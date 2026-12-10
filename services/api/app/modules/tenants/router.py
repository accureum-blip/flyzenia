from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.core.db import Uow
from app.core.errors import NotFound

router = APIRouter(prefix="/v1/tenants", tags=["tenants"])


class PublicTenant(BaseModel):
    id: UUID
    code: str
    name: str
    kind: str
    default_currency: str
    default_locale: str


@router.get("/resolve", response_model=PublicTenant,
            summary="Resolve a storefront host name to its tenant (public)")
async def resolve_tenant(uow: Uow, host: str = Query(min_length=1, max_length=253)) -> PublicTenant:
    hostname = host.split(":", 1)[0].strip().lower().rstrip(".")
    async with uow.system():
        row = (
            await uow.execute(
                """
                select t.id, t.code, t.name, t.kind::text as kind, t.default_currency, t.default_locale
                from public.tenant_domains d
                join public.tenants t on t.id = d.tenant_id
                where d.domain = :host and d.verified_at is not null and t.status = 'active'
                """,
                {"host": hostname},
            )
        ).first()
    if row is None:
        raise NotFound("No active storefront for this host")
    return PublicTenant(**row._mapping)
