"""Who is selling, to whom, through which channel. Drives routing, pricing and attribution."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import Request

from app.core.db import UnitOfWork
from app.core.errors import Forbidden, NotFound, Unprocessable
from app.modules.agency.access import require_agent
from app.modules.pricing.engine import ResellerTerm
from app.modules.resellers.chain import load_chain

STOREFRONT_HOST_HEADER = "x-storefront-host"
CURRENCY_HEADER = "x-currency"   # storefront shoppers: one of the brand's selling currencies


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
    pricing_profile_id: UUID | None = None
    api_client_id: UUID | None = None  # Phase 9
    resellers: tuple[ResellerTerm, ...] = ()   # upstream partners' terms, root first (Phase 6)
    reseller_path: tuple[UUID, ...] = ()       # every upstream partner, root first
    sandbox: bool = False                      # API test key: the mock supplier only (Phase 9)

    def as_dict(self) -> dict[str, str | None]:
        return {
            "tenant_id": str(self.tenant_id), "tenant_code": self.tenant_code, "channel": self.channel,
            "currency": self.currency, "user_id": str(self.user_id) if self.user_id else None,
            "partner_id": str(self.partner_id) if self.partner_id else None,
            "pricing_profile_id": str(self.pricing_profile_id) if self.pricing_profile_id else None,
            "api_client_id": str(self.api_client_id) if self.api_client_id else None,
        }


def _channel_for(kind: str, partner_id: UUID | None) -> str:
    if partner_id is not None:
        return "b2b"
    return "white_label" if kind == "white_label" else "b2c"


PRODUCT_NAMES = {"flights": "Flights", "hotels": "Hotels", "cars": "Car rentals", "cruises": "Cruises"}
STOREFRONT_PRODUCT = {"flight": "flights", "hotel": "hotels", "car": "cars", "cruise": "cruises"}


async def resolve_sales_context(uow: UnitOfWork, request: Request, product: str = "flight") -> SalesContext:
    """Signed-in callers sell in their own tenant. Anonymous storefront callers are
    identified by the storefront host (header set by the storefront server). Shoppers and brand staff may only
    buy products the storefront sells."""
    p = uow.principal
    async with uow.system():
        if p is not None:
            row = (await uow.execute(
                """select t.id, t.code, t.kind::text as kind, t.default_currency, s.currencies, s.products
                   from public.tenants t left join public.tenant_settings s on s.tenant_id = t.id
                   where t.id = :id and t.status = 'active'""", {"id": p.tenant_id})).first()
        else:
            host = storefront_host(request)
            if not host:
                raise Unprocessable(f"Anonymous requests must send the {STOREFRONT_HOST_HEADER} header")
            row = (await uow.execute(_HOST_SQL, {"host": host})).first()
    if row is None:
        raise NotFound("No active storefront for this request")
    if p is not None and p.partner_id is not None:
        return await _partner_context(uow, row, product)
    return _shopper_context(row, request.headers.get(CURRENCY_HEADER), p.user_id if p else None, product)


_HOST_SQL = """
    select t.id, t.code, t.kind::text as kind, t.default_currency, s.currencies, s.products
    from public.tenant_domains d join public.tenants t on t.id = d.tenant_id
    left join public.tenant_settings s on s.tenant_id = t.id
    where d.domain = :host and d.status = 'verified' and t.status = 'active'"""


def storefront_host(request: Request) -> str:
    return (request.headers.get(STOREFRONT_HOST_HEADER) or "").split(":", 1)[0].strip().lower()


def _shopper_context(row: Any, wanted_currency: str | None, user_id: UUID | None,
                     product: str = "flight") -> SalesContext:
    wanted = STOREFRONT_PRODUCT[product]
    if row.products is not None and wanted not in row.products:
        raise Forbidden(f"{PRODUCT_NAMES[wanted]} are not sold on this storefront", extra={"code": "product_disabled"})
    return SalesContext(
        tenant_id=row.id, tenant_code=row.code, tenant_kind=row.kind,
        currency=_currency(wanted_currency, row.default_currency.strip(), row.currencies),
        channel=_channel_for(row.kind, None), user_id=user_id,
    )


async def storefront_context(uow: UnitOfWork, host: str, currency: str | None = None) -> SalesContext:
    """An anonymous shopper on the storefront at `host` (metasearch feeds price offers this way)."""
    async with uow.system():
        row = (await uow.execute(_HOST_SQL, {"host": host.split(":", 1)[0].strip().lower()})).first()
    if row is None:
        raise NotFound("No active storefront for this site")
    return _shopper_context(row, currency, None)


def _currency(wanted: str | None, default: str, allowed: list[str] | None) -> str:
    """The shopper's chosen currency if the brand sells in it, else the brand's default."""
    wanted = (wanted or "").strip().upper()
    return wanted if wanted and allowed and wanted in allowed else default


async def _partner_context(uow: UnitOfWork, tenant: Any, product: str = "flight") -> SalesContext:
    """Partner users sell on the B2B channel, in their partner's currency, while the partner is active, and only
    hotels, cars or cruises their partner account allows."""
    agent = await require_agent(uow, "search.execute")
    if product != "flight":
        async with uow.system():
            allowed = (await uow.execute(
                "select allowed_products from public.b2b_partner_settings where partner_id = :p",
                {"p": agent.partner_id})).scalar_one_or_none() or []
        if product not in allowed:
            name = PRODUCT_NAMES[STOREFRONT_PRODUCT[product]]
            raise Forbidden(f"{name} are not enabled for your agency", extra={"code": "product_disabled"})
    resellers, path = await load_chain(uow, agent.partner_id)
    return SalesContext(
        tenant_id=tenant.id, tenant_code=tenant.code, tenant_kind=tenant.kind, currency=agent.currency,
        channel="b2b", user_id=agent.user_id, partner_id=agent.partner_id, partner_type=agent.partner_type,
        pricing_profile_id=agent.pricing_profile_id, resellers=resellers, reseller_path=path,
    )
