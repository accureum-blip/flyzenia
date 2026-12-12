"""A shopper's own saved travellers on the storefront (Phase 1 gap: saved travellers in the UI).

Travellers belong to the shopper's customer record in the storefront's tenant (the same record their
bookings use). Passport numbers are encrypted; only the last four characters come back.
"""

from uuid import UUID

from fastapi import APIRouter, Request

from app.core import audit
from app.core.auth import CurrentPrincipal
from app.core.db import UnitOfWork, Uow
from app.core.errors import Forbidden
from app.modules.agency.schemas import TravellerIn, TravellerOut
from app.modules.customers import travellers
from app.modules.customers.service import ensure_self_customer, self_customer_id
from app.modules.sales.context import SalesContext, resolve_sales_context

router = APIRouter(prefix="/v1/me/travellers", tags=["customers"])


async def _context(uow: UnitOfWork, request: Request) -> SalesContext:
    if uow.principal is not None and uow.principal.is_anonymous:
        raise Forbidden("Create an account to save travellers", extra={"code": "account_required"})
    ctx = await resolve_sales_context(uow, request)
    if ctx.channel not in ("b2c", "white_label"):
        raise Forbidden("Saved travellers here are for storefront accounts; partners keep them on customer profiles")
    return ctx


async def _own_customer(uow: UnitOfWork, ctx: SalesContext) -> UUID:
    """Created on first use, exactly as the first booking would."""
    assert uow.principal is not None
    found = await self_customer_id(uow, ctx)
    if found is not None:
        return found
    async with uow.system():
        name = (await uow.execute("select full_name from public.user_profiles where id = :u",
                                  {"u": uow.principal.user_id})).scalar()
    email = uow.principal.email or ""
    return await ensure_self_customer(uow, ctx, full_name=name or email, email=email, phone=None)


@router.get("", response_model=list[TravellerOut], summary="My saved travellers")
async def list_mine(request: Request, principal: CurrentPrincipal, uow: Uow) -> list[TravellerOut]:
    customer_id = await self_customer_id(uow, await _context(uow, request))
    return await travellers.list_travellers(uow, customer_id) if customer_id else []


@router.post("", status_code=201, response_model=list[TravellerOut], summary="Save a traveller")
async def add_mine(body: TravellerIn, request: Request, principal: CurrentPrincipal, uow: Uow) -> list[TravellerOut]:
    ctx = await _context(uow, request)
    customer_id = await _own_customer(uow, ctx)
    await travellers.check_room(uow, customer_id)
    traveller_id = await travellers.insert_traveller(uow, customer_id, body)
    await audit.record(uow, action="customer.traveller_added", resource_type="customer", resource_id=customer_id,
                       tenant_id=ctx.tenant_id, metadata={"traveller_id": str(traveller_id)})
    return await travellers.list_travellers(uow, customer_id)


@router.put("/{traveller_id}", response_model=list[TravellerOut],
            summary="Replace a saved traveller (omit document_number to keep the stored one)")
async def update_mine(traveller_id: UUID, body: TravellerIn, request: Request, principal: CurrentPrincipal,
                      uow: Uow) -> list[TravellerOut]:
    ctx = await _context(uow, request)
    customer_id = await _own_customer(uow, ctx)
    await travellers.update_traveller(uow, customer_id, traveller_id, body)
    await audit.record(uow, action="customer.traveller_updated", resource_type="customer", resource_id=customer_id,
                       tenant_id=ctx.tenant_id, metadata={"traveller_id": str(traveller_id)})
    return await travellers.list_travellers(uow, customer_id)


@router.delete("/{traveller_id}", response_model=list[TravellerOut], summary="Remove a saved traveller")
async def delete_mine(traveller_id: UUID, request: Request, principal: CurrentPrincipal,
                      uow: Uow) -> list[TravellerOut]:
    ctx = await _context(uow, request)
    customer_id = await _own_customer(uow, ctx)
    await travellers.delete_traveller(uow, customer_id, traveller_id)
    await audit.record(uow, action="customer.traveller_removed", resource_type="customer", resource_id=customer_id,
                       tenant_id=ctx.tenant_id, metadata={"traveller_id": str(traveller_id)})
    return await travellers.list_travellers(uow, customer_id)
