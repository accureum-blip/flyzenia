"""Who is selling, to whom, through which channel. Drives routing, pricing and attribution."""

from dataclasses import dataclass
from uuid import UUID

from fastapi import Request

from app.core.db import UnitOfWork
from app.core.errors import NotFound, Unprocessable

STOREFRONT_HOST_HEADER = "x-storefront-host"


@dataclass(frozen=True)
class SalesContext:
    tenant_id: UUID
    tenant_code: str
    tenant_kind: str
    currency: str
    channel: str                       # b2c | b2b | white_label | api
    user_id: UUID | None = None
    partner_id: UUID | None = None     # Phase 2+
    partner_type: str | None = None
    api_client_id: UUID | None = None  # Phase 9

    def as_dict(self) -> dict[str, str | None]:
        return {
            "tenant_id": str(self.tenant_id), "tenant_code": self.tenant_code, "channel": self.channel,
            "currency": self.currency, "user_id": str(self.user_id) if self.user_id else None,
            "partner_id": str(self.partner_id) if self.partner_id else None,
            "api_client_id": str(self.api_client_id) if self.api_client_id else None,
        }


def _channel_for(kind: str, partner_id: UUID | None) -> str:
    if partner_id is not None:
        return "b2b"
    return "white_label" if kind == "white_label" else "b2c"


async def resolve_sales_context(uow: UnitOfWork, request: Request) -> SalesContext:
    """Signed-in callers sell in their own tenant. Anonymous storefront callers are
    identified by the storefront host (header set by the storefront server)."""
    p = uow.principal
    async with uow.system():
        if p is not None:
            row = (await uow.execute(
                "select id, code, kind::text as kind, default_currency from public.tenants "
                "where id = :id and status = 'active'", {"id": p.tenant_id})).first()
        else:
            host = (request.headers.get(STOREFRONT_HOST_HEADER) or "").split(":", 1)[0].strip().lower()
            if not host:
                raise Unprocessable(f"Anonymous requests must send the {STOREFRONT_HOST_HEADER} header")
            row = (await uow.execute(
                """select t.id, t.code, t.kind::text as kind, t.default_currency
                   from public.tenant_domains d join public.tenants t on t.id = d.tenant_id
                   where d.domain = :host and d.verified_at is not null and t.status = 'active'""",
                {"host": host})).first()
    if row is None:
        raise NotFound("No active storefront for this request")
    partner_id = p.partner_id if p else None
    return SalesContext(
        tenant_id=row.id, tenant_code=row.code, tenant_kind=row.kind, currency=row.default_currency,
        channel=_channel_for(row.kind, partner_id), user_id=p.user_id if p else None, partner_id=partner_id,
    )
