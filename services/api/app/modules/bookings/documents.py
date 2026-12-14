"""Customer documents for a booking, in the selling brand's name (docs/AGENCY_CRM.md, part C).

* itinerary: e-ticket and itinerary - passengers with ticket numbers, flights, seats and bags.
* receipt: what the customer paid - fare, service fee, extras, payments and refunds.

Both carry the brand's logo (top left) when it has one.

The caller must be able to see the booking (the customer, the agency's staff or platform staff). The brand on a
white-label booking is the agency (its name, colour, contact details and footer); otherwise the platform.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from uuid import UUID

from app.core.db import UnitOfWork
from app.core.errors import Conflict
from app.core.images import logo_for_pdf
from app.core.pdf import A4, MARGIN, Document, Image
from app.core.runtime import runtime
from app.modules.bookings import queries
from app.modules.bookings.schemas import BookingOut
from app.modules.partners import branding as partner_branding
from app.modules.whitelabel.brands import logo_url

Kind = Literal["itinerary", "receipt"]


@dataclass(frozen=True)
class Brand:
    name: str
    color: str
    contact: str
    footer: str | None
    logo: Image | None = None


async def _brand(uow: UnitOfWork, tenant_id: UUID) -> Brand:
    async with uow.system():
        r = (await uow.execute(
            """select coalesce(b.display_name, t.name) as name, coalesce(b.primary_color, '#0f172a') as color,
                      b.support_email::text as email, b.support_phone as phone, b.footer_text, b.logo_path
               from public.tenants t left join public.tenant_branding b on b.tenant_id = t.id
               where t.id = :t""", {"t": tenant_id})).one()
    contact = " · ".join(x for x in (r.email, r.phone) if x)
    logo = await logo_for_pdf(runtime().redis, r.logo_path, logo_url(r.logo_path))
    return Brand(name=r.name, color=r.color, contact=contact, footer=r.footer_text, logo=logo)


def _amt(v: Decimal | str, currency: str) -> str:
    return f"{Decimal(v):,.2f} {currency}"


PRODUCT_LABEL = {"hotel": "Hotel stay", "car": "Car rental", "cruise": "Cruise"}
START_END = {"hotel": ("Check-in", "Check-out"), "car": ("Pick-up", "Drop-off"),
             "cruise": ("Embarkation", "Disembarkation")}


def _header(doc: Document, brand: Brand, heading: str, b: BookingOut) -> None:
    doc.band(brand.color)
    if brand.logo is not None:
        used = doc.image(brand.logo, MARGIN, A4[1] - MARGIN + 10, max_w=160, max_h=44)
        doc.line(used, 2)
    doc.text(MARGIN, brand.name, size=16, bold=True, width=300)
    doc.text(360, heading, size=12, bold=True, width=185)
    doc.line(16, 8)
    if brand.contact:
        doc.text(MARGIN, brand.contact, size=9, width=300)
    doc.text(360, f"Booking reference: {b.reference}", size=10, bold=True)
    doc.line()
    doc.text(360, f"Status: {b.status.replace('_', ' ')}", size=9)
    doc.line(9)
    if b.supplier_reference:
        who = "Airline" if b.product == "flight" else "Supplier"
        doc.text(360, f"{who} reference: {b.supplier_reference}", size=9)
        doc.line(9)
    doc.text(360, f"Booked: {b.created_at:%d %b %Y}", size=9)
    doc.line(9, 14)


def _footer(doc: Document, brand: Brand, note: str) -> None:
    doc.line(4, 10)
    doc.ensure(40)
    doc.text(MARGIN, note, size=8, width=495)
    doc.line(8)
    if brand.footer:
        doc.text(MARGIN, brand.footer, size=8, width=495)
        doc.line(8)


def voucher_pdf(b: BookingOut, brand: Brand, supplier_note: str | None = None) -> bytes:
    """Hotels, cars and cruises: one voucher with the stay, rental or cabin, and the guests."""
    doc = Document(f"{brand.name} voucher {b.reference}")
    _header(doc, brand, "VOUCHER", b)
    for item in b.items:
        stay = item.stay
        if stay is None:
            continue
        start, end = START_END.get(item.product_type, ("From", "To"))
        doc.text(MARGIN, f"{PRODUCT_LABEL.get(item.product_type, 'Booking')}: {stay.name}", size=12, bold=True,
                 width=495)
        doc.line(12, 4)
        doc.text(MARGIN, f"{stay.category} · {stay.location_name}", size=9, width=495)
        doc.line(9, 8)
        rows = [(start, f"{item.departure_at:%a %d %b %Y %H:%M}" if item.departure_at else ""),
                (end, f"{item.arrival_at:%a %d %b %Y %H:%M}" if item.arrival_at else "")]
        long = {k: str(v) for k, v in stay.facts.items() if len(str(v)) > 70}
        rows += [(k.replace("_", " ").capitalize(), str(v)) for k, v in stay.facts.items() if k not in long]
        if stay.features:
            rows.append(("Included", ", ".join(stay.features)))
        for label, value in rows:
            doc.row([(MARGIN, 120, label, "left"), (172, 373, value, "left")])
        doc.line(4, 10)
        for key, value in long.items():   # e.g. the supplier's rate comments, shown in full
            doc.text(MARGIN, key.replace("_", " ").capitalize(), size=9, bold=True)
            doc.line(9, 3)
            doc.paragraph(MARGIN, value, width=495, size=8)
            doc.line(2, 4)
        if stay.cancellation_policy:
            doc.paragraph(MARGIN, f"Cancellation: {stay.cancellation_policy}", width=495, size=8)
            doc.line(2, 8)

    doc.text(MARGIN, "Guests", size=11, bold=True)
    doc.line(11, 6)
    doc.row([(MARGIN, 250, "Name", "left"), (305, 80, "Type", "left"), (390, 155, "Voucher number", "left")],
            bold=True)
    doc.rule()
    for p in b.passengers:
        name = " ".join(x for x in ((p.title or "").capitalize(), p.given_name, p.family_name.upper()) if x)
        doc.row([(MARGIN, 250, name, "left"), (305, 80, p.passenger_type, "left"),
                 (390, 155, p.ticket_number or "not issued yet", "left")])
    if supplier_note:
        doc.line(4, 6)
        doc.paragraph(MARGIN, supplier_note, width=495, size=8)
    _footer(doc, brand, "Show this voucher on arrival with photo ID for the lead guest. Times are local.")
    return doc.render()


def itinerary_pdf(b: BookingOut, brand: Brand, supplier_note: str | None = None) -> bytes:
    if b.product != "flight":
        return voucher_pdf(b, brand, supplier_note)
    doc = Document(f"{brand.name} itinerary {b.reference}")
    _header(doc, brand, "E-TICKET AND ITINERARY", b)

    doc.text(MARGIN, "Passengers", size=11, bold=True)
    doc.line(11, 6)
    doc.row([(MARGIN, 250, "Name", "left"), (305, 80, "Type", "left"), (390, 155, "E-ticket number", "left")],
            bold=True)
    doc.rule()
    for p in b.passengers:
        name = " ".join(x for x in ((p.title or "").capitalize(), p.given_name, p.family_name.upper()) if x)
        doc.row([(MARGIN, 250, name, "left"), (305, 80, p.passenger_type, "left"),
                 (390, 155, p.ticket_number or "not issued yet", "left")])
    doc.line(4, 10)

    doc.text(MARGIN, "Flights", size=11, bold=True)
    doc.line(11, 6)
    doc.row([(MARGIN, 70, "Flight", "left"), (122, 110, "From", "left"), (234, 110, "To", "left"),
             (346, 95, "Departs", "left"), (443, 95, "Arrives", "left")], bold=True)
    doc.rule()
    for item in b.items:
        for s in item.segments:
            doc.row([(MARGIN, 70, f"{s.carrier}{s.flight_number}", "left"), (122, 110, s.origin, "left"),
                     (234, 110, s.destination, "left"), (346, 95, f"{s.departure_at:%d %b %Y %H:%M}", "left"),
                     (443, 95, f"{s.arrival_at:%d %b %Y %H:%M}", "left")])
            doc.row([(MARGIN, 495, f"{s.carrier_name} · {s.cabin.replace('_', ' ')}", "left")], size=8)
        fare = " · ".join(x for x in (item.fare_brand, None if item.refundable is None else
                                      ("refundable" if item.refundable else "non-refundable")) if x)
        if fare:
            doc.row([(MARGIN, 495, f"Fare: {fare}", "left")], size=8)
        doc.line(2, 4)

    if b.extras:
        names = {p.id: f"{p.given_name} {p.family_name}" for p in b.passengers}
        doc.text(MARGIN, "Seats and bags", size=11, bold=True)
        doc.line(11, 6)
        for e in b.extras:
            what = f"Seat {e.seat}" if e.kind == "seat" and e.seat else e.description
            doc.row([(MARGIN, 250, names.get(e.passenger_id, ""), "left"),
                     (305, 240, f"{what}{f' x{e.quantity}' if e.quantity > 1 else ''}", "left")])
    _footer(doc, brand, "Times are local to each airport. Check in online with the airline using the airline "
                        "reference, and bring the travel document entered for each passenger.")
    return doc.render()


def receipt_pdf(b: BookingOut, brand: Brand, fees: Decimal, extras: Decimal) -> bytes:
    captured = sum((p.captured_amount for p in b.payments), Decimal(0))
    if captured <= 0:
        raise Conflict("Nothing has been paid for this booking yet", extra={"code": "not_paid"})
    cur = b.currency
    doc = Document(f"{brand.name} receipt {b.reference}")
    _header(doc, brand, "RECEIPT", b)
    doc.text(MARGIN, "Billed to", size=10, bold=True)
    doc.line()
    for line in (b.customer_name, b.contact_email):
        if line:
            doc.text(MARGIN, line, width=300)
            doc.line()
    doc.line(4)
    pax = len(b.passengers)
    stay = b.items[0].stay if b.items else None
    if stay is not None:
        what = f"{PRODUCT_LABEL.get(b.product, 'Booking')}: {stay.name} ({pax} guest{'s' if pax > 1 else ''})"
    else:
        route = " / ".join(f"{i.origin}-{i.destination}" for i in b.items if i.origin and i.destination)
        what = f"Flights {route} ({pax} passenger{'s' if pax > 1 else ''})"
    promo = b.promo_discount_amount
    lines = [(what, b.total_amount + promo - fees - extras)]
    if fees:
        lines.append(("Service fee", fees))
    if extras:
        lines.append(("Seats and bags", extras))
    if promo:
        lines.append((f"Discount ({b.promotion})" if b.promotion else "Discount", -promo))
    doc.row([(MARGIN, 370, "Description", "left"), (435, 110, "Amount", "right")], bold=True)
    doc.rule()
    for text, amount in lines:
        doc.row([(MARGIN, 370, text, "left"), (435, 110, _amt(amount, cur), "right")])
    doc.rule()
    doc.row([(300, 130, "Total", "left"), (435, 110, _amt(b.total_amount, cur), "right")], bold=True)
    doc.line(4, 10)
    doc.text(MARGIN, "Payments", size=10, bold=True)
    doc.line()
    refunded = Decimal(0)
    for p in b.payments:
        if p.captured_amount > 0:
            label = {"deposit": "Deposit", "balance": "Balance"}.get(p.purpose, f"{p.method.capitalize()} payment")
            doc.row([(MARGIN, 370, f"{label}, {p.created_at:%d %b %Y}", "left"),
                     (435, 110, _amt(p.captured_amount, cur), "right")])
        if p.refunded_amount > 0:
            refunded += p.refunded_amount
            doc.row([(MARGIN, 370, "Refunded", "left"), (435, 110, _amt(-p.refunded_amount, cur), "right")])
    doc.rule()
    doc.row([(300, 130, "Paid", "left"), (435, 110, _amt(captured - refunded, cur), "right")], bold=True)
    d = b.deposit
    if d is not None and d.balance_paid_at is None and b.status == "confirmed":
        doc.row([(300, 130, f"Balance due by {d.balance_due_at:%d %b %Y}", "left"),
                 (435, 110, _amt(d.balance_amount, cur), "right")], bold=True)
    taxes = "airline taxes" if b.product == "flight" else "taxes"
    by_card = any(p.method == "card" and p.captured_amount > 0 for p in b.payments)
    paid = f"Payment received by card on behalf of {brand.name}." if by_card else f"Issued by {brand.name}."
    _footer(doc, brand, f"Prices include {taxes}. {paid}")
    return doc.render()


async def render(uow: UnitOfWork, booking_id: UUID, kind: Kind) -> tuple[str, bytes]:
    """(filename, PDF). get_booking applies the caller's visibility."""
    b = await queries.get_booking(uow, booking_id)
    brand = await _brand(uow, b.tenant_id)
    if b.partner_id is not None:
        own = await partner_branding.effective(uow, b.partner_id)
        if own is not None:   # the selling agency's own brand (or its distributor's)
            contact = " · ".join(x for x in (own.support_email, own.support_phone) if x)
            logo = await logo_for_pdf(runtime().redis, own.logo_path, partner_branding.logo_url(own.logo_path))
            brand = Brand(name=own.name, color=own.color, contact=contact, footer=own.footer, logo=logo)
    if kind == "itinerary":
        name = "itinerary" if b.product == "flight" else "voucher"
        async with uow.system():
            note = (await uow.execute("select supplier_meta ->> 'voucher_note' from public.bookings where id = :b",
                                      {"b": booking_id})).scalar()
        return f"{name}-{b.reference}.pdf", itinerary_pdf(b, brand, note)
    async with uow.system():
        s = (await uow.execute("select fees_amount, extras_amount from public.booking_commercial_snapshots "
                               "where booking_id = :b", {"b": booking_id})).one()
    return f"receipt-{b.reference}.pdf", receipt_pdf(b, brand, s.fees_amount, s.extras_amount)
