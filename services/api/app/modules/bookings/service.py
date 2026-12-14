"""Booking commands: create from an offer, pay, request cancellation.

Supplier booking, capture, ticketing and refunds happen in background jobs
(app.modules.bookings.fulfilment) so a slow supplier never holds an HTTP
request or a database transaction open.
"""

import json
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from app.core import audit
from app.core.crypto import encrypt_pii, last4
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, NotFound, Unauthenticated, Unprocessable
from app.core.jobs import enqueue
from app.core.money import ZERO
from app.core.runtime import runtime
from app.modules.agency.access import load_agent, require_in_scope
from app.modules.bookings import queries
from app.modules.bookings.schemas import (
    BalancePayment,
    BookingCreate,
    BookingOut,
    CancelRequest,
    ContactIn,
    PassengerIn,
    PaymentCreate,
)
from app.modules.customers.service import ensure_self_customer, self_customer_id
from app.modules.customers.travellers import resolve_passengers, save_new_travellers
from app.modules.funds import accounts as funds
from app.modules.ledger.service import credit, debit, post
from app.modules.payments.gateway import get_gateway
from app.modules.pricing.engine import PriceBreakdown
from app.modules.promotions import service as promotions
from app.modules.sales.context import SalesContext
from app.modules.search.extras import ResolvedExtra, cached_extras, extras_total, resolve_extras
from app.modules.search.offers import CachedOffer
from app.modules.search.service import revalidate_offer

PAYMENT_WINDOW = timedelta(minutes=30)


@dataclass(frozen=True)
class Attribution:
    """Who sold a B2B booking (blueprint §9.2). Empty for B2C and white-label."""
    partner_id: UUID | None = None
    parent_partner_id: UUID | None = None
    organisation_id: UUID | None = None
    branch_id: UUID | None = None
    team_id: UUID | None = None
    quote_id: UUID | None = None
    corporate_employee_id: UUID | None = None
    downstream_reference: str | None = None   # the selling partner's own file reference (Phase 6)


def check_price(offer: CachedOffer, expected_total: Decimal, extras: list[ResolvedExtra] | None = None,
                discount: Decimal = Decimal(0)) -> None:
    price = offer.price
    total = price.total_amount + extras_total(extras or []) - discount
    if total != expected_total:
        raise Conflict("The price has changed", extra={
            "code": "price_changed", "new_total": str(total), "currency": price.currency})


def check_passengers(offer: CachedOffer, passengers: list[PassengerIn]) -> None:
    wanted = Counter(px.passenger_type for px in passengers)
    if dict(wanted) != dict(offer.supplier.passengers):
        raise Unprocessable("Passengers do not match the offer",
                            extra={"expected": dict(offer.supplier.passengers), "received": dict(wanted)})
    if not any(px.passenger_type == "adult" for px in passengers):
        raise Unprocessable("At least one adult is required")


async def create_booking(uow: UnitOfWork, ctx: SalesContext, body: BookingCreate) -> BookingOut:
    p = uow.principal
    if p is None:
        raise Unauthenticated("Sign in to book")
    if ctx.channel not in ("b2c", "white_label"):
        raise Forbidden("Partner users book through the agent desk (/v1/partner/bookings)")

    offer, _ = await revalidate_offer(uow, ctx, body.offer_id)
    passengers = await resolve_passengers(uow, await self_customer_id(uow, ctx), body.passengers)
    check_passengers(offer, passengers)
    extras = resolve_extras(offer, await cached_extras(offer.id) if body.extras else None,
                            [(e.service_id, e.quantity) for e in body.extras],
                            [px.passenger_type for px in passengers])
    promo = await promotions.apply(uow, ctx, promotions.flight_trip(offer), body.promo_code, user_id=p.user_id,
                                   email=body.contact.email)
    check_price(offer, body.expected_total, extras, promo.amount if promo else Decimal(0))
    lead = next(px for px in passengers if px.passenger_type == "adult")
    customer_id = await ensure_self_customer(
        uow, ctx, full_name=f"{lead.given_name} {lead.family_name}", email=body.contact.email,
        phone=body.contact.phone)
    if body.save_travellers:
        await save_new_travellers(uow, customer_id, [e for e in body.passengers if isinstance(e, PassengerIn)])
    booking_id = await insert_booking(uow, ctx, offer, passengers, body.contact, customer_id, Attribution(),
                                      extras=extras, promo=promo)
    return await queries.get_booking(uow, booking_id)


async def insert_booking(uow: UnitOfWork, ctx: SalesContext, offer: CachedOffer, passengers: list[PassengerIn],
                         contact: ContactIn, customer_id: UUID, who: Attribution, *,
                         status: str = "pending_payment", extras: list[ResolvedExtra] | None = None,
                         promo: promotions.Applied | None = None) -> UUID:
    """Write booking, items, passengers and the commercial snapshot; audit it. Caller has authorised.

    status 'pending_approval' (corporate) holds the booking until the airline's offer expires, so approvers have
    as long as possible; otherwise the payment window applies. API bookings have no user (booked by the client)."""
    assert uow.principal is not None or ctx.api_client_id is not None
    assert status in ("pending_payment", "pending_approval")
    price = offer.price
    extras = extras or []
    extras_amount = extras_total(extras)
    total = price.total_amount + extras_amount - (promo.amount if promo else Decimal(0))
    expires_at = (offer.supplier.expires_at if status == "pending_approval"
                  else min(offer.supplier.expires_at, datetime.now(UTC) + PAYMENT_WINDOW))

    async with uow.system():
        booking_id = await insert_header(
            uow, ctx, who, contact, customer_id, status=status, provider_id=offer.provider_id,
            provider_code=offer.supplier.provider_code, offer_ref=offer.supplier.offer_ref, currency=price.currency,
            total=total, expires_at=expires_at)

        for seq, j in enumerate(offer.supplier.journeys, start=1):
            details = {
                "segments": [{**s.__dict__, "departure_at": s.departure_at.isoformat(),
                              "arrival_at": s.arrival_at.isoformat()} for s in j.segments],
                "fare_brand": offer.supplier.fare.brand, "refundable": offer.supplier.fare.refundable,
                "checked_bags": offer.supplier.fare.checked_bags, "duration_minutes": j.duration_minutes,
            }
            await uow.execute(
                """insert into public.booking_items
                     (booking_id, sequence, origin, destination, departure_at, arrival_at, details)
                   values (:b, :seq, :o, :d, :dep, :arr, cast(:details as jsonb))""",
                {"b": booking_id, "seq": seq, "o": j.origin, "d": j.destination, "dep": j.departure_at,
                 "arr": j.arrival_at, "details": json.dumps(details)},
            )

        await insert_passengers(uow, booking_id, passengers)
        await insert_snapshot(uow, ctx, booking_id, price, total, extras_amount, promo)
        if promo:
            await promotions.record(uow, promo, booking_id, ctx.tenant_id,
                                    uow.principal.user_id if uow.principal else None, contact.email)

        for x in extras:
            await uow.execute(
                """insert into public.booking_extras
                     (booking_id, passenger_id, kind, supplier_service_id, description, journey_index, segment_index,
                      seat, quantity, supplier_currency, supplier_unit_amount, currency, unit_amount, amount)
                   select :b, p.id, :kind, :sid, :descr, :j, :s, :seat, :q, :sc, :su, :cur, :unit, :amount
                   from public.booking_passengers p where p.booking_id = :b and p.sequence = :seq""",
                {"b": booking_id, "seq": x.passenger_sequence, "kind": x.kind, "sid": x.service_id,
                 "descr": x.description, "j": x.journey_index, "s": x.segment_index, "seat": x.seat,
                 "q": x.quantity, "sc": x.supplier_currency, "su": x.supplier_unit_amount, "cur": x.currency,
                 "unit": x.unit_amount, "amount": x.amount},
            )

    await audit.record(uow, action="booking.created", resource_type="booking", resource_id=booking_id,
                       tenant_id=ctx.tenant_id,
                       after={"total": str(total), "currency": price.currency, "channel": ctx.channel,
                              "promotion": {"code": promo.code, "name": promo.name, "amount": str(promo.amount)}
                              if promo else None,
                              "extras": [{"kind": x.kind, "description": x.description,
                                          "passenger": x.passenger_sequence, "quantity": x.quantity,
                                          "amount": str(x.amount)} for x in extras] or None,
                              "provider": offer.supplier.provider_code,
                              "partner_id": str(who.partner_id) if who.partner_id else None,
                              "quote_id": str(who.quote_id) if who.quote_id else None,
                              "corporate_employee_id": str(who.corporate_employee_id)
                              if who.corporate_employee_id else None, "status": status})
    return booking_id


async def insert_header(uow: UnitOfWork, ctx: SalesContext, who: Attribution, contact: ContactIn, customer_id: UUID,
                        *, status: str, provider_id: UUID, provider_code: str, offer_ref: str, currency: str,
                        total: Decimal, expires_at: datetime, product: str = "flight",
                        deposit: Decimal | None = None, balance_due_at: datetime | None = None) -> UUID:
    """The bookings row, for any product. Call inside uow.system()."""
    assert uow.principal is not None or ctx.api_client_id is not None
    booking_id: UUID = (await uow.execute(
        """
        insert into public.bookings
          (tenant_id, sales_channel, customer_id, booked_by_user_id, partner_id, parent_partner_id,
           organisation_id, branch_id, team_id, quote_id, corporate_employee_id, provider_id, provider_code,
           supplier_offer_ref, currency, total_amount, contact_email, contact_phone, offer_expires_at, status,
           reseller_path, downstream_reference, api_client_id, product, deposit_amount, balance_due_at)
        values (:tenant, cast(:channel as public.sales_channel), :customer, :user, :partner, :parent,
                :org, :branch, :team, :quote, :employee, :provider,
                :provider_code, :offer_ref, :currency, :total, :email, :phone, :expires,
                cast(:status as public.booking_status), cast(:path as uuid[]), :dref, :api_client, :product,
                :deposit, :balance_due)
        returning id
        """,
        {"tenant": ctx.tenant_id, "channel": ctx.channel, "customer": customer_id,
         "user": uow.principal.user_id if uow.principal else None, "api_client": ctx.api_client_id,
         "partner": who.partner_id, "parent": who.parent_partner_id, "org": who.organisation_id,
         "branch": who.branch_id, "team": who.team_id, "quote": who.quote_id,
         "employee": who.corporate_employee_id, "status": status, "provider": provider_id,
         "provider_code": provider_code, "offer_ref": offer_ref, "currency": currency, "total": total,
         "email": contact.email, "phone": contact.phone, "expires": expires_at,
         "path": [str(x) for x in ctx.reseller_path], "dref": who.downstream_reference, "product": product,
         "deposit": deposit, "balance_due": balance_due_at},
    )).scalar_one()
    return booking_id


async def insert_passengers(uow: UnitOfWork, booking_id: UUID, passengers: list[PassengerIn]) -> None:
    """Travellers or guests. Call inside uow.system()."""
    for seq, px in enumerate(passengers, start=1):
        await uow.execute(
            """insert into public.booking_passengers
                 (booking_id, sequence, passenger_type, title, given_name, family_name, date_of_birth, gender,
                  nationality, document_type, document_number_enc, document_number_last4, document_expiry,
                  document_country)
               values (:b, :seq, cast(:ptype as public.traveller_type), :title, :given, :family, :dob,
                       cast(:gender as public.gender), :nat, :doc_type, :doc_enc, :doc_last4, :doc_exp,
                       :doc_country)""",
            {"b": booking_id, "seq": seq, "ptype": px.passenger_type, "title": px.title,
             "given": px.given_name.strip(), "family": px.family_name.strip(), "dob": px.date_of_birth,
             "gender": px.gender, "nat": px.nationality, "doc_type": px.document_type,
             "doc_enc": encrypt_pii(px.document_number), "doc_last4": last4(px.document_number),
             "doc_exp": px.document_expiry, "doc_country": px.document_country},
        )


async def insert_snapshot(uow: UnitOfWork, ctx: SalesContext, booking_id: UUID, price: PriceBreakdown,
                          total: Decimal, extras_amount: Decimal = Decimal(0),
                          promo: promotions.Applied | None = None) -> None:
    """What was sold and how it was priced (immutable). Call inside uow.system()."""
    await uow.execute(
        """insert into public.booking_commercial_snapshots
             (booking_id, supplier_currency, supplier_amount, supplier_taxes, fx_rate, fx_source,
              selling_currency, base_amount, markup_amount, commission_amount, fees_amount, total_amount,
              discount_amount, agency_markup_amount, pricing_profile_id, applied_rules, pricing_inputs,
              reseller_markup_amount, reseller_markups, extras_amount, promo_discount_amount, promotion_code)
           values (:b, :sc, :sa, :st, :fx, :fxs, :cur, :base, :markup, :comm, :fees, :total,
                   :disc, :agency, :profile, cast(:rules as jsonb), cast(:inputs as jsonb),
                   :reseller, cast(:reseller_lines as jsonb), :extras, :promo, :promo_code)""",
        {"b": booking_id, "sc": price.supplier_currency, "sa": price.supplier_amount,
         "st": price.supplier_taxes, "fx": price.fx_rate, "fxs": price.fx_source, "cur": price.currency,
         "base": price.base_amount, "markup": price.markup_amount, "comm": price.commission_amount,
         "fees": price.fees_amount, "total": total, "extras": extras_amount,
         "disc": price.discount_amount, "agency": price.agency_markup_amount, "profile": ctx.pricing_profile_id,
         "rules": json.dumps(price.applied_rules), "inputs": json.dumps(price.inputs),
         "reseller": price.reseller_markup_amount, "reseller_lines": json.dumps(price.reseller_markups),
         "promo": promo.amount if promo else Decimal(0),
         "promo_code": (promo.code or promo.name) if promo else None},
    )


async def lock_booking(uow: UnitOfWork, booking_id: UUID):
    async with uow.system():
        b = (await uow.execute(
            """select id, reference, tenant_id, status::text as status, booked_by_user_id, currency, total_amount,
                      offer_expires_at, contact_email::text as contact_email, partner_id, branch_id, team_id,
                      api_client_id, deposit_amount, balance_due_at, balance_paid_at, product
               from public.bookings where id = :id for update""", {"id": booking_id})).first()
    if b is None:
        raise NotFound("Booking not found")
    return b


async def _require_actor(uow: UnitOfWork, b, permission: str, *, creator_may: bool = True) -> None:
    p = uow.principal
    if p is None:
        raise Unauthenticated()
    if b.partner_id is not None and p.partner_id is not None:
        await _require_partner_actor(uow, b, permission, creator_may=creator_may)
        return
    if b.booked_by_user_id == p.user_id:
        return
    if await uow.has_permission(permission) or await uow.has_permission(permission, "tenant", b.tenant_id):
        return
    # Do not reveal whether someone else's booking exists.
    visible = (await uow.execute("select 1 from public.bookings where id = :id", {"id": b.id})).first()
    if visible is None:
        raise NotFound("Booking not found")
    raise Forbidden(f"Missing permission '{permission}'")


async def _require_partner_actor(uow: UnitOfWork, b, permission: str, *, creator_may: bool) -> None:
    """Partner bookings: the partner must be active; the agent who made it may complete it,
    anything else needs the permission at the booking's own branch/team/partner scope."""
    agent = await load_agent(uow)
    if agent.partner_id != b.partner_id:
        raise NotFound("Booking not found")
    if creator_may and b.booked_by_user_id == agent.user_id:
        return
    visible = (await uow.execute("select 1 from public.bookings where id = :id", {"id": b.id})).first()
    if visible is None:
        raise NotFound("Booking not found")
    await require_in_scope(uow, permission, partner_id=b.partner_id, branch_id=b.branch_id, team_id=b.team_id)


async def pay_booking(uow: UnitOfWork, booking_id: UUID, body: PaymentCreate) -> BookingOut:
    b = await lock_booking(uow, booking_id)
    await _require_actor(uow, b, "bookings.create" if b.partner_id else "bookings.amend")
    await settle_payment(uow, b, body)
    return await queries.get_booking(uow, booking_id)


async def settle_payment(uow: UnitOfWork, b, body: PaymentCreate) -> None:
    """Pay a locked booking the caller may pay: partner funds or a card authorisation."""
    booking_id = b.id
    if b.partner_id is not None:
        async with uow.system():
            methods = (await uow.execute("select payment_methods from public.b2b_partner_settings "
                                         "where partner_id = :p", {"p": b.partner_id})).scalar_one()
        if queries.METHOD_SETTING[body.method] not in methods:
            label = {"card": "Card payment", "wallet": "Wallet payment", "credit": "Credit"}[body.method]
            raise Unprocessable(f"{label} is not enabled for your account",
                                extra={"code": "payment_method_not_allowed", "allowed": list(methods)})
    elif body.method != "card":
        raise Unprocessable("Only card payment is available", extra={"code": "payment_method_not_allowed"})
    if b.status not in queries.PAYABLE:
        raise Conflict(f"Booking cannot be paid in status '{b.status}'")
    if b.offer_expires_at <= datetime.now(UTC):
        raise Conflict("The payment window has closed; please search again", extra={"code": "booking_expired"})
    if body.method in funds.FUNDS_METHODS:
        await pay_from_funds(uow, b, body.method)
        return
    assert body.payment_token is not None

    rt = runtime()
    gateway = get_gateway(rt.redis, rt.settings.payment_gateway)
    async with uow.system():
        attempt = (await uow.execute("select count(*) + 1 from public.payments where booking_id = :id",
                                     {"id": booking_id})).scalar_one()
    # Cruises booked on a deposit: the card pays the deposit now, the balance is paid later (pay_balance).
    amount, purpose = (b.deposit_amount, "deposit") if b.deposit_amount is not None else (b.total_amount, "full")
    result = await gateway.authorise(
        amount=amount, currency=b.currency, token=body.payment_token,
        idempotency_key=f"auth:{booking_id}:{attempt}",
        description=f"Booking {b.reference}" + (" deposit" if purpose == "deposit" else ""))

    async with uow.system():
        payment_id = (await uow.execute(
            """insert into public.payments (booking_id, tenant_id, method, gateway, gateway_reference, status,
                                            currency, amount, failure_code, failure_message, purpose)
               values (:b, :t, 'card', :gw, :ref, cast(:status as public.payment_status), :cur, :amt, :fc, :fm,
                       :purpose)
               returning id""",
            {"b": booking_id, "t": b.tenant_id, "gw": gateway.name, "ref": result.reference,
             "status": "authorised" if result.success else "failed", "cur": b.currency, "amt": amount,
             "fc": result.error_code, "fm": result.error_message, "purpose": purpose},
        )).scalar_one()
        await uow.execute(
            """insert into public.payment_events (payment_id, kind, amount, success, gateway_reference,
                                                  gateway_status, error_code)
               values (:p, 'authorise', :amt, :ok, :ref, :st, :err)""",
            {"p": payment_id, "amt": amount, "ok": result.success, "ref": result.reference,
             "st": result.status, "err": result.error_code},
        )
        if result.success:
            await uow.set_status_reason("payment authorised")
            await uow.execute("update public.bookings set status = 'payment_authorised', payment_source = 'card' "
                              "where id = :id", {"id": booking_id})
        else:
            await uow.set_status_reason(f"payment declined: {result.error_code}")
            await uow.execute("update public.bookings set status = 'payment_failed' where id = :id",
                              {"id": booking_id})

    await audit.record(uow, action="booking.payment_authorised" if result.success else "booking.payment_failed",
                       resource_type="booking", resource_id=booking_id, tenant_id=b.tenant_id,
                       metadata={"payment_id": str(payment_id), "error_code": result.error_code})
    if result.success:
        enqueue(uow, "bookings.fulfil", booking_id=str(booking_id))


async def pay_balance(uow: UnitOfWork, booking_id: UUID, body: BalancePayment) -> BookingOut:
    """Cruises booked on a deposit: charge the balance to a card at once; vouchers follow (bookings.fulfil).
    A declined card shows as a failed balance payment and can be retried."""
    b = await lock_booking(uow, booking_id)
    await _require_actor(uow, b, "bookings.amend")
    if b.deposit_amount is None:
        raise Conflict("This booking was paid in full", extra={"code": "no_balance"})
    if b.balance_paid_at is not None:
        raise Conflict("The balance is already paid", extra={"code": "balance_paid"})
    if b.status != "confirmed":
        raise Conflict(f"The balance cannot be paid while the booking is {b.status.replace('_', ' ')}",
                       extra={"code": "not_payable"})
    async with uow.system():
        deposit_in = (await uow.execute(
            "select 1 from public.payments where booking_id = :id and purpose = 'deposit' and status = 'captured'",
            {"id": b.id})).first()
    if deposit_in is None:
        raise Conflict("The deposit is still being processed; try again in a minute",
                       extra={"code": "deposit_pending"})
    amount = b.total_amount - b.deposit_amount
    rt = runtime()
    gateway = get_gateway(rt.redis, rt.settings.payment_gateway)
    async with uow.system():
        attempt = (await uow.execute("select count(*) + 1 from public.payments where booking_id = :id",
                                     {"id": b.id})).scalar_one()
    auth = await gateway.authorise(amount=amount, currency=b.currency, token=body.payment_token,
                                   idempotency_key=f"balance:{b.id}:{attempt}",
                                   description=f"Booking {b.reference} balance")
    cap = (await gateway.capture(reference=auth.reference, amount=amount, currency=b.currency,
                                 idempotency_key=f"capture:balance:{b.id}:{attempt}")
           if auth.success and auth.reference else None)
    ok = auth.success and cap is not None and cap.success
    error = auth.error_code if not auth.success else (cap.error_code if cap is not None else None)
    async with uow.system():
        payment_id = (await uow.execute(
            """insert into public.payments (booking_id, tenant_id, method, gateway, gateway_reference, status,
                                            currency, amount, captured_amount, failure_code, failure_message,
                                            purpose)
               values (:b, :t, 'card', :gw, :ref, cast(:status as public.payment_status), :cur, :amt, :cap, :fc,
                       :fm, 'balance')
               returning id""",
            {"b": b.id, "t": b.tenant_id, "gw": gateway.name, "ref": auth.reference,
             "status": "captured" if ok else ("authorised" if auth.success else "failed"), "cur": b.currency,
             "amt": amount, "cap": amount if ok else ZERO, "fc": error, "fm": auth.error_message},
        )).scalar_one()
        await uow.execute(
            """insert into public.payment_events (payment_id, kind, amount, success, gateway_reference,
                                                  gateway_status, error_code)
               values (:p, 'authorise', :amt, :ok, :ref, :st, :err)""",
            {"p": payment_id, "amt": amount, "ok": auth.success, "ref": auth.reference, "st": auth.status,
             "err": auth.error_code})
        if cap is not None:
            await uow.execute(
                """insert into public.payment_events (payment_id, kind, amount, success, gateway_reference,
                                                      gateway_status, error_code)
                   values (:p, 'capture', :amt, :ok, :ref, :st, :err)""",
                {"p": payment_id, "amt": amount, "ok": cap.success, "ref": cap.reference, "st": cap.status,
                 "err": cap.error_code})
        if ok:
            await post(uow, tenant_id=b.tenant_id, kind="payment_capture", external_ref=f"capture:{payment_id}",
                       description=f"Balance paid for {b.reference}", currency=b.currency, booking_id=b.id,
                       payment_id=payment_id,
                       lines=[debit("psp_clearing", amount), credit("customer_deposits", amount)])
            await uow.execute("update public.bookings set balance_paid_at = now() where id = :id", {"id": b.id})
    await audit.record(uow, action="booking.balance_paid" if ok else "booking.balance_failed",
                       resource_type="booking", resource_id=b.id, tenant_id=b.tenant_id,
                       metadata={"payment_id": str(payment_id), "amount": str(amount), "error_code": error})
    if ok:   # a declined card is recorded on the booking (payments) and the balance stays due
        enqueue(uow, "bookings.fulfil", booking_id=str(b.id))
    return await queries.get_booking(uow, booking_id)


async def pay_from_funds(uow: UnitOfWork, b, method: str) -> None:
    """Hold the partner's net amount on its wallet or credit; fulfilment captures it on confirmation."""
    async with uow.system():
        net = (await uow.execute("select total_amount - agency_markup_amount from public.booking_commercial_snapshots "
                                 "where booking_id = :id", {"id": b.id})).scalar_one()
        payment_id = await funds.hold(uow, booking=b, method=method, amount=net)
        await uow.set_status_reason(f"{method} funds held")
        # Wallet and credit pay the whole net amount at once, so a cruise deposit booking is paid in full.
        await uow.execute("update public.bookings set status = 'payment_authorised', "
                          "payment_source = cast(:m as public.payment_source), "
                          "balance_paid_at = case when deposit_amount is not null then now() end where id = :id",
                          {"id": b.id, "m": method})
    await audit.record(uow, action="booking.payment_authorised", resource_type="booking", resource_id=b.id,
                       tenant_id=b.tenant_id, metadata={"payment_id": str(payment_id), "method": method,
                                                        "amount": str(net)})
    enqueue(uow, "bookings.fulfil", booking_id=str(b.id))


async def request_cancellation(uow: UnitOfWork, booking_id: UUID, body: CancelRequest) -> BookingOut:
    b = await lock_booking(uow, booking_id)
    await _require_actor(uow, b, "bookings.cancel", creator_may=False)
    await cancel_locked(uow, b, body.reason or "requested by customer")
    return await queries.get_booking(uow, booking_id)


async def cancel_locked(uow: UnitOfWork, b, reason: str) -> None:
    """Cancel a locked booking the caller may cancel: at once before payment, else via the supplier (job)."""
    booking_id = b.id
    async with uow.system():
        if b.status in queries.PAYABLE or b.status == "pending_approval":
            await uow.set_status_reason(reason)
            await uow.execute("update public.bookings set status = 'cancelled', cancelled_at = now(), "
                              "cancellation_reason = :r where id = :id", {"id": booking_id, "r": reason})
            await uow.execute("update public.corporate_booking_approvals set status = 'cancelled' "
                              "where booking_id = :id and status = 'pending'", {"id": booking_id})
        elif b.status in ("confirmed", "ticketed"):
            await uow.set_status_reason(reason)
            await uow.execute("update public.bookings set status = 'cancel_requested', cancellation_reason = :r "
                              "where id = :id", {"id": booking_id, "r": reason})
            enqueue(uow, "bookings.cancel", booking_id=str(booking_id))
        else:
            raise Conflict(f"Booking cannot be cancelled in status '{b.status}'")
    await audit.record(uow, action="booking.cancel_requested", resource_type="booking", resource_id=booking_id,
                       tenant_id=b.tenant_id, metadata={"reason": reason, "from_status": b.status})
