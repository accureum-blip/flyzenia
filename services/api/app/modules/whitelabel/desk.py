"""The agent desk for white-label agency staff (docs/AGENCY_CRM.md, part C).

Agency staff sign in to the console, search with their storefront's prices (their tenant, white-label channel)
and book for one of the agency's customers. The customer pays by card through a link to the agency's own site:

    /pay/<token>   token = signed {u: "pay", b: booking, t: tenant, e: expiry}

The token is the only key: it opens that booking's payment page until the airline's offer runs out, nothing more.
"""

import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import Request

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, NotFound, Unauthenticated, Unprocessable
from app.modules.bookings import queries
from app.modules.bookings.schemas import BookingOut, ContactIn, PassengerIn, PaymentCreate
from app.modules.bookings.service import (
    Attribution,
    check_passengers,
    check_price,
    insert_booking,
    lock_booking,
    settle_payment,
)
from app.modules.customers.travellers import resolve_passengers, save_new_travellers
from app.modules.marketing import links
from app.modules.notifications.service import queue_email
from app.modules.products import service as products
from app.modules.products.schemas import ProductBookingCreate
from app.modules.sales.context import SalesContext, resolve_sales_context, storefront_host
from app.modules.search.service import revalidate_offer
from app.modules.whitelabel.brands import storefront_url
from app.modules.whitelabel.schemas import (
    DeskBookingIn,
    DeskCustomerIn,
    DeskCustomerOut,
    DeskProductBookingIn,
    PaymentLinkOut,
)
from app.suppliers.products import Product


async def _own_desk(uow: UnitOfWork, tenant_id: UUID, permission: str) -> Any:
    """Only the agency's own staff use the desk: they search and sell at their storefront's prices."""
    if uow.principal is None:
        raise Unauthenticated()
    if uow.principal.tenant_id != tenant_id or not await uow.has_permission(permission, "tenant", tenant_id):
        raise Forbidden("The agent desk is for the agency's own staff")
    async with uow.system():
        tenant = (await uow.execute("select * from public.tenants where id = :t", {"t": tenant_id})).first()
    if tenant is None or tenant.kind != "white_label":
        raise Forbidden("The agent desk is for the agency's own staff")
    if tenant.status != "active":
        raise Forbidden("Your storefront is not active", extra={"code": "brand_inactive"})
    return tenant


async def create_customer(uow: UnitOfWork, tenant_id: UUID, body: DeskCustomerIn) -> DeskCustomerOut:
    await _own_desk(uow, tenant_id, "customers.manage")
    assert uow.principal is not None
    async with uow.system():
        row = (await uow.execute(
            """insert into public.customers (tenant_id, full_name, email, phone, customer_type, notes,
                                             created_by_user_id)
               values (:t, :n, :e, :p, :ct, :notes, :by)
               returning id, full_name, email::text as email, phone, customer_type""",
            {"t": tenant_id, "n": body.full_name.strip(), "e": body.email, "p": body.phone,
             "ct": body.customer_type, "notes": body.notes, "by": uow.principal.user_id})).one()
    await audit.record(uow, action="customer.created", resource_type="customer", resource_id=row.id,
                       tenant_id=tenant_id, after={"full_name": row.full_name, "email": row.email, "via": "desk"})
    return DeskCustomerOut(**row._mapping)


async def _desk_sale(uow: UnitOfWork, request: Request, tenant_id: UUID, customer_id: UUID,
                     contact: ContactIn | None, product: str = "flight") -> tuple[SalesContext, Any, ContactIn]:
    """The desk sells at the agency's storefront prices to one of its active customers."""
    await _own_desk(uow, tenant_id, "bookings.create")
    ctx = await resolve_sales_context(uow, request, product)
    if ctx.tenant_id != tenant_id or ctx.channel != "white_label":
        raise Forbidden("The agent desk is for the agency's own staff")
    async with uow.system():
        customer = (await uow.execute(
            """select id, full_name, email::text as email, phone, status::text as status from public.customers
               where id = :c and tenant_id = :t""", {"c": customer_id, "t": tenant_id})).first()
    if customer is None:
        raise NotFound("Customer not found")
    if customer.status != "active":
        raise Unprocessable(f"This customer is {customer.status}")
    if contact is None:
        if not customer.email:
            raise Unprocessable("Add the customer's email, or give a contact email for the booking",
                                extra={"code": "contact_required"})
        contact = ContactIn(email=customer.email, phone=customer.phone)
    return ctx, customer, contact


async def create_booking(uow: UnitOfWork, request: Request, tenant_id: UUID, body: DeskBookingIn) -> BookingOut:
    ctx, customer, contact = await _desk_sale(uow, request, tenant_id, body.customer_id, body.contact)
    offer, _ = await revalidate_offer(uow, ctx, body.offer_id)
    passengers = await resolve_passengers(uow, customer.id, body.passengers)
    check_passengers(offer, passengers)
    check_price(offer, body.expected_total)
    if body.save_travellers:
        await save_new_travellers(uow, customer.id, [e for e in body.passengers if isinstance(e, PassengerIn)])
    booking_id = await insert_booking(uow, ctx, offer, passengers, contact, customer.id, Attribution())
    return await queries.get_booking(uow, booking_id)


async def create_product_booking(uow: UnitOfWork, request: Request, tenant_id: UUID, product: Product,
                                 body: DeskProductBookingIn) -> BookingOut:
    """A hotel, car or cruise for one of the agency's customers, held for payment by link (cruises: the deposit)."""
    ctx, customer, contact = await _desk_sale(uow, request, tenant_id, body.customer_id, body.contact, product)
    offer, _ = await products.revalidate(uow, ctx, product, body.offer_id)
    guests = await resolve_passengers(uow, customer.id, body.guests)
    products.check_guests(offer, guests)
    if offer.price.total_amount != body.expected_total:
        raise Conflict("The price has changed", extra={
            "code": "price_changed", "new_total": str(offer.price.total_amount), "currency": offer.price.currency})
    if body.save_travellers:
        await save_new_travellers(uow, customer.id, [g for g in body.guests if isinstance(g, PassengerIn)])
    booking = ProductBookingCreate(offer_id=body.offer_id, expected_total=body.expected_total, guests=body.guests,
                                   contact=contact)
    booking_id = await products.insert_product_booking(uow, ctx, offer, guests, booking, customer.id)
    return await queries.get_booking(uow, booking_id)


# ------------------------------------------------------------ payment links --
async def _primary_url(uow: UnitOfWork, tenant_id: UUID) -> str:
    async with uow.system():
        domain = (await uow.execute(
            """select domain from public.tenant_domains where tenant_id = :t and status = 'verified'
               order by is_primary desc, created_at limit 1""", {"t": tenant_id})).scalar()
    url = storefront_url(domain)
    if url is None:
        raise Conflict("The storefront has no verified domain", extra={"code": "no_domain"})
    return url


async def payment_link(uow: UnitOfWork, tenant_id: UUID, booking_id: UUID, *, email: bool) -> PaymentLinkOut:
    tenant = await _own_desk(uow, tenant_id, "bookings.create")
    async with uow.system():
        b = (await uow.execute(
            """select b.id, b.reference, b.status::text as status, b.offer_expires_at, b.currency, b.total_amount,
                      b.contact_email::text as contact_email, c.full_name,
                      (select coalesce(i.details->>'name', i.origin || ' - ' || i.destination)
                         from public.booking_items i
                        where i.booking_id = b.id order by i.sequence limit 1) as route
               from public.bookings b join public.customers c on c.id = b.customer_id
               where b.id = :b and b.tenant_id = :t and b.sales_channel = 'white_label'""",
            {"b": booking_id, "t": tenant_id})).first()
    if b is None:
        raise NotFound("Booking not found")
    if b.status not in queries.PAYABLE:
        raise Conflict(f"This booking is {b.status.replace('_', ' ')}; there is nothing to pay",
                       extra={"code": "not_payable"})
    if b.offer_expires_at <= datetime.now(UTC):
        raise Conflict("The payment window has closed; book again", extra={"code": "booking_expired"})
    token = links.sign({"u": "pay", "b": str(b.id), "t": str(tenant_id), "e": int(b.offer_expires_at.timestamp())})
    url = f"{await _primary_url(uow, tenant_id)}/pay/{token}"
    if email:
        async with uow.system():
            brand = (await uow.execute("select display_name from public.tenant_branding where tenant_id = :t",
                                       {"t": tenant_id})).scalar() or tenant.name
        await queue_email(uow, tenant_id=tenant_id, template="payment_link", recipient=b.contact_email,
                          payload={"name": b.full_name, "reference": b.reference, "route": b.route or "",
                                   "total": f"{b.total_amount:.2f}", "currency": b.currency.strip(), "link": url,
                                   "expires": f"{b.offer_expires_at:%d %b %Y %H:%M} UTC", "brand": brand},
                          dedupe_key=f"payment_link:{b.id}:{int(time.time())}")
    await audit.record(uow, action="booking.payment_link_sent" if email else "booking.payment_link_created",
                       resource_type="booking", resource_id=b.id, tenant_id=tenant_id,
                       metadata={"emailed_to": b.contact_email if email else None})
    return PaymentLinkOut(url=url, expires_at=b.offer_expires_at, emailed_to=b.contact_email if email else None)


async def _from_token(uow: UnitOfWork, request: Request, token: str) -> tuple[UUID, UUID]:
    payload = links.verify(token, "pay")
    if payload is None:
        raise NotFound("This payment link is not valid or has expired", extra={"code": "link_invalid"})
    booking_id, tenant_id = UUID(payload["b"]), UUID(payload["t"])
    host = storefront_host(request)
    if host:      # opened on a storefront: it must be the agency's own
        async with uow.system():
            on_brand = (await uow.execute(
                """select 1 from public.tenant_domains where domain = :h and tenant_id = :t and status = 'verified'""",
                {"h": host, "t": tenant_id})).first()
        if on_brand is None:
            raise NotFound("This payment link is not valid or has expired", extra={"code": "link_invalid"})
    return booking_id, tenant_id


async def booking_by_link(uow: UnitOfWork, request: Request, token: str) -> BookingOut:
    booking_id, _ = await _from_token(uow, request, token)
    async with uow.system():
        booking = await queries.get_booking(uow, booking_id)
    return booking.model_copy(update={"commercial": None})


async def pay_by_link(uow: UnitOfWork, request: Request, token: str, payment_token: str) -> BookingOut:
    booking_id, _ = await _from_token(uow, request, token)
    b = await lock_booking(uow, booking_id)
    await settle_payment(uow, b, PaymentCreate(method="card", payment_token=payment_token))
    return await booking_by_link(uow, request, token)
