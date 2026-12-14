"""XML.AGENCY (City.Travel) flight API v3.17 adapter - SOAP 1.2.

Flow: AeroSearch -> AeroPrebook (price) -> AeroBook (book) -> ConfirmBook (ticket); AnnulateBook voids/cancels,
OrderInfo retrieves (also by our booking reference, for recovery after a timeout), GetMessageStack /
SetMessageStack carry schedule changes and supplier comments, GetCompanyBalance shows the deposit.

Connection settings (non-secret): base_url, api_login, device_id, currency, language, max_transfers,
preferred_airlines, max_offers. Secrets: api_password, token_guid.

Supplier error rule (spec §1.1): when Success is false, ErrorString may be shown to users only if
ErrorCode >= 1000; otherwise a standard wording is used. SOAP faults are integration problems.

Times are the airports' local wall-clock times, carried as UTC-tagged datetimes like the rest of the platform's
supplier data; journey durations are computed from FlightMinutes plus connection times, never across time zones.
"""

import base64
import json
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from typing import Any
from xml.etree.ElementTree import Element  # type only; parsing uses defusedxml
from xml.sax.saxutils import escape

import httpx
from defusedxml.ElementTree import ParseError, fromstring

from app.suppliers.base import (
    BookingPassenger,
    Cabin,
    CancellationResult,
    FareTerms,
    FlightSearchCriteria,
    Journey,
    OfferNotFound,
    Segment,
    SupplierBooking,
    SupplierOffer,
    SupplierPending,
    SupplierRejected,
    SupplierUnavailable,
)
from app.suppliers.countries import ALPHA3

TEST_URL = "http://test-api.xml.agency/SiteCity"
TEST_TOKEN = "00000000-0000-0000-0000-000000000000"  # noqa: S105 - the documented public sandbox token
NS_SOAP = "http://www.w3.org/2003/05/soap-envelope"
NS_COMMON = "http://schemas.datacontract.org/2004/07/SiteCity.Common"
NS_ARRAYS = "http://schemas.microsoft.com/2003/10/Serialization/Arrays"
NS_XSI = "http://www.w3.org/2001/XMLSchema-instance"
DS = "http://schemas.datacontract.org/2004/07/"

CABIN_OUT: dict[str, str] = {"economy": "Econom", "premium_economy": "PremiumEconomy", "business": "Business",
                             "first": "First"}
CABIN_IN: dict[str, Cabin] = {"econom": "economy", "economy": "economy", "premiumeconomy": "premium_economy",
                              "business": "business", "first": "first"}
AGE_TYPE = {"adult": "Adult", "child": "Child", "infant": "Infant"}
GENERIC_ERROR = "The supplier could not process the request"
OFFER_TTL = timedelta(minutes=20)
HTTP_TIMEOUT = 60.0


# ------------------------------------------------------------------ XML helpers
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el: Element | None, name: str) -> Element | None:
    if el is None:
        return None
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _children(el: Element | None, name: str) -> list[Element]:
    return [] if el is None else [c for c in el if _local(c.tag) == name]


def _descendants(el: Element | None, name: str) -> list[Element]:
    return [] if el is None else [c for c in el.iter() if _local(c.tag) == name]


def _text(el: Element | None, name: str, default: str = "") -> str:
    c = _child(el, name)
    return (c.text or "").strip() if c is not None and c.text else default


def _dec(value: str, default: Decimal = Decimal(0)) -> Decimal:
    try:
        return Decimal(value) if value else default
    except InvalidOperation:
        return default


def _int(value: str, default: int = 0) -> int:
    try:
        return int(value)
    except ValueError:
        return default


def _bool(el: Element | None, name: str) -> bool:
    return _text(el, name).lower() == "true"


def _dt(value: str) -> datetime:
    """'DD.MM.YYYY HH:MM' (or with seconds) -> datetime."""
    for fmt in ("%d.%m.%Y %H:%M", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y"):
        try:
            return datetime.strptime(value.strip(), fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    raise SupplierRejected(f"unexpected date from supplier: {value!r}")


def _ddmmyyyy(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def _x(value: object) -> str:
    return escape(str(value))


def _tag(name: str, value: object | None, prefix: str = "a") -> str:
    if value is None or value == "":
        return f'<{prefix}:{name} i:nil="true"/>'
    return f"<{prefix}:{name}>{_x(value)}</{prefix}:{name}>"


def _encode_ref(spec: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(spec, sort_keys=True).encode()).decode().rstrip("=")


def _decode_ref(ref: str) -> dict[str, Any]:
    try:
        spec = json.loads(base64.urlsafe_b64decode(ref + "=" * (-len(ref) % 4)))
    except (ValueError, json.JSONDecodeError) as exc:
        raise OfferNotFound("unknown offer") from exc
    if not isinstance(spec, dict) or "oc" not in spec or "sg" not in spec:
        raise OfferNotFound("unknown offer")
    return spec


def supplier_message(code: int, message: str) -> str:
    """Spec §1.1: only codes >= 1000 carry user-facing text."""
    return message if code >= 1000 and message else GENERIC_ERROR


# --------------------------------------------------------------------- adapter
class XmlAgencyProvider:
    def __init__(self, code: str, settings: Mapping[str, Any], secrets: Mapping[str, Any],
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.code = code
        self.base_url = str(settings.get("base_url") or TEST_URL)
        self.login = str(settings.get("api_login") or "")
        self.device_id = str(settings.get("device_id") or "")
        self.currency = str(settings.get("currency") or "EUR").upper()
        self.language = str(settings.get("language") or "EN").upper()
        self.max_transfers = settings.get("max_transfers")
        self.preferred_airlines = str(settings.get("preferred_airlines") or "").replace(" ", "")
        self.max_offers = int(settings.get("max_offers") or 60)
        self.password = str(secrets.get("api_password") or "")
        self.token = str(secrets.get("token_guid") or TEST_TOKEN)
        self._transport = transport

    # ------------------------------------------------------------ transport
    def _credentials(self, element: str = "credentials") -> str:
        return (
            f'<{element} xmlns:a="{NS_COMMON}" xmlns:i="{NS_XSI}">'
            f"{_tag('ApiLogin', self.login)}{_tag('ApiPassword', self.password)}"
            f'<a:AuthExtendedData i:nil="true"/>{_tag("Currency", self.currency)}'
            f"{_tag('DeviceId', self.device_id)}{_tag('Language', self.language)}"
            f"{_tag('TokenGuid', self.token)}</{element}>"
        )

    async def _call(self, interface: str, method: str, params: str, *, auth_element: str = "credentials") -> Element:
        """POST one SOAP request; returns the <MethodResult> element. Raises on transport errors and faults."""
        if not self.login or not self.password:
            raise SupplierUnavailable(f"{self.code}: API login and password are not configured")
        envelope = (
            f'<s:Envelope xmlns:s="{NS_SOAP}"><s:Body><{method} xmlns="http://tempuri.org/">'
            f"{self._credentials(auth_element)}{params}</{method}></s:Body></s:Envelope>"
        )
        headers = {"Content-Type": f'application/soap+xml; charset=utf-8; action="http://tempuri.org/{interface}/{method}"'}
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, transport=self._transport) as client:
                response = await client.post(self.base_url, content=envelope.encode(), headers=headers)
        except httpx.HTTPError as exc:
            raise SupplierUnavailable(f"{self.code}: {type(exc).__name__}") from exc
        try:
            root = fromstring(response.content)
        except ParseError as exc:
            raise SupplierUnavailable(f"{self.code}: HTTP {response.status_code}, response is not XML") from exc
        fault = _descendants(root, "Fault")
        if fault:
            generic = _descendants(fault[0], "GenericException")
            code = _int(_text(generic[0], "Code"), -1) if generic else -1
            desc = _text(generic[0], "Description") if generic else ""
            reason = desc or " ".join(t.text or "" for t in _descendants(fault[0], "Text")).strip()
            raise SupplierUnavailable(f"{self.code}: SOAP fault {code}: {reason or 'unknown'}")
        if response.status_code >= 400:
            raise SupplierUnavailable(f"{self.code}: HTTP {response.status_code}")
        result = _descendants(root, f"{method}Result")
        if not result:
            raise SupplierUnavailable(f"{self.code}: {method} response has no result")
        return result[0]

    @staticmethod
    def _ok(result: Element) -> tuple[bool, int, str]:
        return _bool(result, "Success"), _int(_text(result, "ErrorCode"), -1), _text(result, "ErrorString")

    def _require_ok(self, result: Element, exc: type[SupplierRejected] = SupplierRejected) -> None:
        ok, code, message = self._ok(result)
        if not ok:
            raise exc(supplier_message(code, message))

    # --------------------------------------------------------------- search
    def _search_params(self, c: FlightSearchCriteria) -> str:
        legs = [(c.departure_date, c.origin, c.destination)]
        if c.return_date:
            legs.append((c.return_date, c.destination, c.origin))
        flights = "".join(f"<a:SearchFlight>{_tag('Date', _ddmmyyyy(d))}{_tag('IATAFrom', o)}{_tag('IATATo', t)}"
                          f"</a:SearchFlight>" for d, o, t in legs)
        filters = ""
        if self.max_transfers not in (None, "") or self.preferred_airlines:
            inner = ""
            if self.max_transfers not in (None, ""):
                inner += _tag("MaxTransfers", int(self.max_transfers))
            if self.preferred_airlines:
                inner += _tag("PreferedAirline", self.preferred_airlines)
            filters = f"<a:AeroFilters>{inner}</a:AeroFilters>"
        return (
            f'<aeroSearchParams xmlns:a="{DS}SiteCity.Avia.Search" xmlns:i="{NS_XSI}">'
            f"{_tag('Adults', c.adults)}{filters}{_tag('Childs', c.children)}"
            f'<a:ExtendedParams i:nil="true"/>{_tag("FlightClass", CABIN_OUT[c.cabin])}{_tag("Infants", c.infants)}'
            f'<a:PartnerName i:nil="true"/><a:SearchFlights>{flights}</a:SearchFlights></aeroSearchParams>'
        )

    async def search(self, criteria: FlightSearchCriteria) -> list[SupplierOffer]:
        result = await self._call("ISiteAvia", "AeroSearch", self._search_params(criteria))
        if not self._ok(result)[0]:
            return []      # "Nothing was found by your query"
        currency = _text(result, "Currency") or self.currency
        airlines = {_text(cv, "Code"): _text(cv, "Value") for cv in _descendants(_child(result, "AirCompany"),
                                                                                   "CodeValue")}
        search_guid = _text(result, "SearchGuid")
        pax = {"adult": criteria.adults, "child": criteria.children, "infant": criteria.infants}
        offers = []
        for fd in _children(_child(result, "FlightData"), "FlightData"):
            try:
                offers.append(self._offer(fd, search_guid, currency, pax, criteria.cabin, airlines,
                                          total=_dec(_text(fd, "TotalPrice")), brand="Standard", tariffs=[]))
            except SupplierRejected:
                continue   # skip one malformed offer rather than the whole result
        offers.sort(key=lambda o: o.total_amount)
        return offers[: self.max_offers]

    def _offer(self, el: Element, search_guid: str, currency: str, pax: dict[str, int], cabin: str,
               airlines: Mapping[str, str], *, total: Decimal, brand: str, tariffs: list[int],
               refundable: bool = False) -> SupplierOffer:
        offer_code = _text(el, "OfferCode")
        infos = _children(_child(el, "Offers"), "OfferInfo")
        if not offer_code or not infos:
            raise SupplierRejected("offer without code or flights")
        journeys, bags = self._journeys(infos, airlines)
        validating = _text(infos[0], "ValidatingAirline") or journeys[0].segments[0].carrier
        spec = {"oc": offer_code, "sg": search_guid, "p": str(total), "cur": currency, "pax": pax, "cab": cabin,
                "t": tariffs}
        return SupplierOffer(
            provider_code=self.code,
            offer_ref=_encode_ref(spec),
            journeys=journeys,
            currency=currency,
            total_amount=total,
            taxes_amount=Decimal(0),      # the API quotes all-inclusive totals only
            passengers={k: v for k, v in pax.items() if v},  # type: ignore[misc]
            fare=FareTerms(brand=brand, refundable=refundable, change_penalty=None, cancel_penalty=None,
                           checked_bags=bags, cabin_bags=1, conditions_known=False),
            validating_carrier=validating,
            expires_at=datetime.now(UTC) + OFFER_TTL,
        )

    def _journeys(self, infos: list[Element], airlines: Mapping[str, str]) -> tuple[list[Journey], int]:
        by_leg: dict[int, list[tuple[Segment, int]]] = {}
        bags: list[int] = []
        for info in infos:
            info_rph = _int(_text(info, "Rph"), 1)
            for s in _descendants(_child(info, "Segments"), "OfferSegment"):
                dep, arr = _child(s, "Departure"), _child(s, "Arrival")
                carrier = _text(s, "MarketingAirline") or _text(s, "FlightNum").split("-")[0]
                cabin = CABIN_IN.get(_text(s, "FlightClass").lower(), "economy")
                seg = Segment(
                    carrier=carrier,
                    carrier_name=_text(s, "MarketingAirlineName") or airlines.get(carrier, carrier),
                    flight_number=_text(s, "FlightNum").replace("-", "").replace(" ", ""),
                    origin=_text(dep, "Iata"), destination=_text(arr, "Iata"),
                    departure_at=_dt(_text(dep, "Date")), arrival_at=_dt(_text(arr, "Date")),
                    cabin=cabin, aircraft=_text(s, "AirCraft") or None,
                )
                by_leg.setdefault(_int(_text(s, "Rph"), info_rph), []).append((seg, _int(_text(s, "FlightMinutes"))))
                bag = _child(s, "Baggage")
                kind, count = _text(bag, "BaggageType"), _int(_text(bag, "Count"))
                bags.append(count if kind == "Pieces" else (1 if kind in ("Kilos", "Pounds") and count > 0 else 0))
        journeys = []
        for leg in sorted(by_leg):
            items = sorted(by_leg[leg], key=lambda x: x[0].departure_at)
            segments = [s for s, _ in items]
            minutes = sum(m for _, m in items)
            for prev, nxt in pairwise(segments):   # connection time, same airport
                minutes += max(0, int((nxt.departure_at - prev.arrival_at).total_seconds() // 60))
            if minutes <= 0:
                minutes = max(0, int((segments[-1].arrival_at - segments[0].departure_at).total_seconds() // 60))
            journeys.append(Journey(origin=segments[0].origin, destination=segments[-1].destination,
                                    departure_at=segments[0].departure_at, arrival_at=segments[-1].arrival_at,
                                    duration_minutes=minutes, segments=segments))
        return journeys, min(bags) if bags else 0

    # ---------------------------------------------------------------- price
    async def price(self, offer_ref: str) -> SupplierOffer:
        spec = _decode_ref(offer_ref)
        params = (f'<aeroPrebookParams xmlns:a="{DS}SiteCity.Avia.Prebook" xmlns:i="{NS_XSI}">'
                  f"{_tag('OfferCode', spec['oc'])}{_tag('SearchGuid', spec['sg'])}</aeroPrebookParams>")
        result = await self._call("ISiteAvia", "AeroPrebook", params)
        self._require_ok(result, OfferNotFound)
        tariffs = self.default_tariffs(result)
        total = _dec(_text(result, "FullPrice")) + sum((p for _, p, _, _ in tariffs), Decimal(0))
        brand = " + ".join(dict.fromkeys(name for _, _, name, _ in tariffs)) or "Standard"
        refundable = bool(tariffs) and all(r for _, _, _, r in tariffs)
        if not _text(result, "OfferCode"):
            oc = result.makeelement("OfferCode", {})
            oc.text = spec["oc"]
            result.append(oc)
        return self._offer(result, _text(result, "SearchGuid") or spec["sg"], _text(result, "Currency")
                           or spec["cur"], spec["pax"], spec["cab"], {}, total=total, brand=brand,
                           tariffs=[i for i, _, _, _ in tariffs], refundable=refundable)

    @staticmethod
    def default_tariffs(result: Element) -> list[tuple[int, Decimal, str, bool]]:
        """One tariff per airline and tariff type, the cheapest (the zero-priced default).

        Returns (id, price, name, refundable) tuples."""
        groups: dict[tuple[str, str], list[Element]] = {}
        for t in _children(_child(result, "Tariffs"), "ServiceInfo"):
            groups.setdefault((_text(t, "AirCompany"), _text(t, "Type")), []).append(t)
        chosen = []
        for options in groups.values():
            best = min(options, key=lambda t: _dec(_text(t, "Price")))
            text = _text(best, "Text").lower()
            refundable = "refundable" in text and "not refundable" not in text and "non-refundable" not in text
            chosen.append((_int(_text(best, "Id")), _dec(_text(best, "Price")), _text(best, "Name"), refundable))
        return chosen

    # ----------------------------------------------------------------- book
    def _pax(self, p: BookingPassenger) -> str:
        if p.gender not in ("male", "female"):
            raise SupplierRejected("passenger gender (male/female) is required by this supplier")
        if p.date_of_birth is None:
            raise SupplierRejected("passenger date of birth is required by this supplier")
        nationality = ALPHA3.get((p.nationality or "").upper())
        return (
            "<b:PaxData>"
            f"{_tag('AgeType', AGE_TYPE[p.passenger_type], 'b')}{_tag('BirthDay', _ddmmyyyy(p.date_of_birth), 'b')}"
            f"{_tag('BirthISO', nationality, 'b')}{_tag('Document', p.document_number, 'b')}"
            f"{_tag('DocumentExDate', _ddmmyyyy(p.document_expiry) if p.document_expiry else None, 'b')}"
            f"{_tag('GenderType', p.gender.capitalize(), 'b')}<b:MiddleName i:nil=\"true\"/>"
            f"{_tag('Name', p.given_name, 'b')}{_tag('Surname', p.family_name, 'b')}"
            "</b:PaxData>"
        )

    async def book(self, offer_ref: str, passengers: list[BookingPassenger], contact_email: str,
                   client_reference: str, contact_phone: str | None = None) -> SupplierBooking:
        existing = await self.retrieve(client_reference)
        if existing is not None and existing.status != "cancelled":
            return existing                         # idempotent by our booking reference
        spec = _decode_ref(offer_ref)
        lead = passengers[0]
        tariffs = "".join(f"<b:int>{int(t)}</b:int>" for t in spec.get("t") or [])
        selected = (f'<a:SelectedTariffs xmlns:b="{NS_ARRAYS}">{tariffs}</a:SelectedTariffs>' if tariffs
                    else f'<a:SelectedTariffs i:nil="true" xmlns:b="{NS_ARRAYS}"/>')
        params = (
            f'<aeroBookParams xmlns:a="{DS}SiteCity.Avia.Booking" xmlns:i="{NS_XSI}">'
            f"{_tag('ClientReference', client_reference[:40])}"
            f"{_tag('CustomerFIO', f'{lead.given_name} {lead.family_name}')}{_tag('Email', contact_email)}"
            f'<a:ExtendedParams i:nil="true"/><a:Marker i:nil="true"/>{_tag("OfferCode", spec["oc"])}'
            f'<a:Partner i:nil="true"/><a:PaxList xmlns:b="{NS_COMMON}">'
            f"{''.join(self._pax(p) for p in passengers)}</a:PaxList>"
            f"{_tag('Phone', contact_phone)}{_tag('SearchGuid', spec['sg'])}"
            f'<a:SelectedServices i:nil="true" xmlns:b="{NS_ARRAYS}"/>{selected}<a:Utm i:nil="true"/>'
            "</aeroBookParams>"
        )
        # If the answer is lost (timeout), the booking may still exist: the job retries and retrieve() finds it.
        result = await self._call("ISiteAvia", "AeroBook", params)
        self._require_ok(result)
        book_id, book_guid = _text(result, "BookId"), _text(result, "BookGuid")
        price = _dec(_text(result, "FullPrice"))
        currency = _text(result, "Currency") or spec["cur"]
        pnrs = [_text(o, "PNR") for o in _children(_child(result, "Offers"), "OfferInfo") if _text(o, "PNR")]
        meta = {"book_id": book_id, "book_guid": book_guid, "price": str(price), "currency": currency,
                "pnrs": pnrs, "confirmable_to": _text(result, "ConfirmableTo")}
        expected = _dec(str(spec.get("p", "0")))
        if expected and price > expected + Decimal("0.01"):
            # Spec §2.4: a price increase at booking must be shown to the customer - release the seats instead.
            await self._annulate(book_id, book_guid)
            raise SupplierRejected(f"the fare increased from {expected} to {price} {currency} while booking")
        return SupplierBooking(supplier_reference=self._reference(book_id, pnrs), status="confirmed", meta=meta)

    @staticmethod
    def _reference(book_id: str, pnrs: list[str]) -> str:
        return "/".join(dict.fromkeys(pnrs)) or f"XA-{book_id}"

    # ------------------------------------------------------------- retrieve
    async def _order_info(self, book_id: str | None, book_guid: str | None,
                          client_reference: str | None = None) -> Element | None:
        search = ""
        if client_reference:
            today = datetime.now(UTC).date()
            search = (f"<a:SearchFilter>{_tag('ClientReference', client_reference[:40])}"
                      f"{_tag('DateFrom', _ddmmyyyy(today - timedelta(days=2)))}"
                      f"{_tag('DateTo', _ddmmyyyy(today + timedelta(days=1)))}</a:SearchFilter>")
        params = (f'<orderInfoParams xmlns:a="{DS}SiteCity.BookInfo.OrderInfo" xmlns:i="{NS_XSI}">'
                  f"{_tag('BookGuid', book_guid or TEST_TOKEN)}{_tag('BookId', book_id or 0)}"
                  f'<a:ExtendedParams i:nil="true"/>{search}</orderInfoParams>')
        result = await self._call("ISiteBookInfo", "OrderInfo", params)
        if not self._ok(result)[0]:
            return None
        return _child(result, "OrderInfoData")

    def _from_order(self, order: Element) -> SupplierBooking:
        status = _text(order, "BookingStatus")
        book_id, book_guid = _text(order, "BookId"), _text(order, "BookGuid")
        infos = _children(_child(order, "MultiGatesInfo"), "OfferInfo")
        pnrs = [_text(i, "OriginPnr") or _text(i, "PNR") for i in infos if _text(i, "OriginPnr") or _text(i, "PNR")]
        tickets: dict[str, list[str]] = {}
        for p in _descendants(_child(order, "MultiGatesInfo"), "OfferPassenger"):
            if _text(p, "TicketNumber"):
                tickets.setdefault(_text(p, "Guid"), []).append(_text(p, "TicketNumber"))
        guids = [_text(p, "PassGuid") for p in _children(_child(order, "PaxDataList"), "PaxData")]
        numbers = [" / ".join(tickets[g]) for g in guids if g in tickets] or [" / ".join(v) for v in tickets.values()]
        price_el = _child(order, "Price")
        meta = {"book_id": book_id, "book_guid": book_guid, "price": _text(price_el, "Value"),
                "currency": _text(price_el, "Currency"), "pnrs": pnrs, "booking_status": status,
                "cancellable": _bool(order, "Cancellable"), "void_deadline_utc": _text(order, "DeadLineDateUtc")}
        state = "cancelled" if status == "Cancelled" else "ticketed" if status == "Booked" and numbers else "confirmed"
        return SupplierBooking(supplier_reference=self._reference(book_id, pnrs), status=state,  # type: ignore[arg-type]
                               ticket_numbers=numbers, meta=meta)

    async def retrieve(self, client_reference: str) -> SupplierBooking | None:
        order = await self._order_info(None, None, client_reference)
        return self._from_order(order) if order is not None and _text(order, "BookId") else None

    @staticmethod
    def _ids(meta: Mapping[str, Any] | None) -> tuple[str, str]:
        if not meta or not meta.get("book_id") or not meta.get("book_guid"):
            raise SupplierRejected("the booking has no XML.Agency order id; it cannot be managed automatically")
        return str(meta["book_id"]), str(meta["book_guid"])

    # --------------------------------------------------------------- ticket
    async def ticket(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> SupplierBooking:
        book_id, book_guid = self._ids(meta)
        order = await self._order_info(book_id, book_guid)
        current = self._from_order(order) if order is not None else None
        if current is not None:
            status = current.meta["booking_status"]
            if current.status == "ticketed":
                return current
            if status == "WaitToBooking":
                raise SupplierPending(f"{self.code}: ticketing of order {book_id} is in progress")
            if status == "Cancelled":
                raise SupplierRejected(f"order {book_id} is cancelled at the supplier")
        price = (meta or {}).get("price") or (current.meta.get("price") if current is not None else None)
        params = (f'<confirmParams xmlns:a="{DS}SiteCity.BookInfo.ConfirmBook" xmlns:i="{NS_XSI}">'
                  f"{_tag('BookGuid', book_guid)}{_tag('BookId', book_id)}{_tag('Price', price)}</confirmParams>")
        result = await self._call("ISiteBookInfo", "ConfirmBook", params, auth_element="authInfo")
        self._require_ok(result)
        confirmed = _child(result, "OrderInfoData")
        if confirmed is None:
            raise SupplierPending(f"{self.code}: order {book_id} confirmation returned no order data")
        booking = self._from_order(confirmed)
        if booking.status == "cancelled":
            raise SupplierRejected(f"ticketing failed: order {book_id} was cancelled by the supplier")
        if booking.status != "ticketed":
            raise SupplierPending(f"{self.code}: ticketing of order {book_id} is in progress")
        return booking

    # --------------------------------------------------------------- cancel
    async def _annulate(self, book_id: str, book_guid: str) -> None:
        params = (f'<annulateBookParams xmlns:a="{DS}SiteCity.BookInfo.AnnulateBook" xmlns:i="{NS_XSI}">'
                  f"{_tag('BookGuid', book_guid)}{_tag('BookId', book_id)}</annulateBookParams>")
        result = await self._call("ISiteBookInfo", "AnnulateBook", params)
        self._require_ok(result)

    async def cancel(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> CancellationResult:
        book_id, book_guid = self._ids(meta)
        order = await self._order_info(book_id, book_guid)
        current = self._from_order(order) if order is not None else None
        price = _dec(str((meta or {}).get("price") or (current.meta["price"] if current else "0")))
        currency = str((meta or {}).get("currency") or (current.meta["currency"] if current else self.currency))
        if current is not None and current.status == "cancelled":
            return CancellationResult(cancelled=True, refund_amount=price, penalty_amount=Decimal(0),
                                      currency=currency)
        if current is not None and current.status == "ticketed":
            deadline = current.meta.get("void_deadline_utc") or ""
            if not current.meta.get("cancellable"):
                raise SupplierRejected("the tickets can no longer be voided; contact the supplier for a refund")
            if deadline and _dt(deadline) < datetime.now(UTC):
                raise SupplierRejected(f"the void deadline ({deadline} UTC) has passed")
        await self._annulate(book_id, book_guid)
        # Void before ticketing, or within the void window: nothing is charged.
        return CancellationResult(cancelled=True, refund_amount=price, penalty_amount=Decimal(0), currency=currency)

    # ---------------------------------------------------------- operations
    async def balance(self) -> dict[str, Any]:
        result = await self._call("ISiteCompany", "GetCompanyBalance", "")
        self._require_ok(result)
        return {"balance": _text(result, "Balance"), "limit": _text(result, "BalanceLimit"),
                "blocked": _bool(result, "Block"), "currency": _text(result, "Currency") or self.currency}

    async def check(self) -> str:
        """Balance when available (production only); otherwise a small test search proves the credentials."""
        try:
            b = await self.balance()
            return (f"Connected. Balance {b['balance']} {b['currency']}, limit {b['limit']}"
                    + (" - account BLOCKED" if b["blocked"] else ""))
        except SupplierRejected:
            pass
        day = datetime.now(UTC).date() + timedelta(days=30)
        offers = await self.search(FlightSearchCriteria(origin="MOW", destination="LED", departure_date=day,
                                                        return_date=None, adults=1))
        return f"Connected. Test search MOW-LED on {day.isoformat()} returned {len(offers)} offers"

    async def messages(self) -> list[dict[str, Any]]:
        """Unread supplier messages (max 100): schedule changes, time-limit changes, comments."""
        result = await self._call("ISiteBookInfo", "GetMessageStack", "")
        self._require_ok(result)
        out = []
        for m in _children(_child(result, "Messages"), "MessageStack"):
            def segs(kind: str, m: Element = m) -> list[dict[str, str]]:
                return [{"flight": _text(s, "FlightNum"), "from": _text(_child(s, "Departure"), "Iata"),
                         "to": _text(_child(s, "Arrival"), "Iata"),
                         "departure": _text(_child(s, "Departure"), "Date"),
                         "arrival": _text(_child(s, "Arrival"), "Date"), "status": _text(s, "Status")}
                        for s in _descendants(_child(_child(m, "Segments"), kind), "MessageStackSegment")]
            out.append({"id": _int(_text(m, "Id")), "book_id": _text(m, "BookId"), "type": _text(m, "Type"),
                        "date": _text(m, "Date"), "comment": _text(m, "Comment"),
                        "old_segments": segs("OldSegments"), "new_segments": segs("NewSegments")})
        return out

    async def ack_messages(self, ids: list[int]) -> None:
        if not ids:
            return
        items = "".join(f"<a:int>{int(i)}</a:int>" for i in ids)
        params = f'<messageStackId xmlns:a="{NS_ARRAYS}" xmlns:i="{NS_XSI}">{items}</messageStackId>'
        result = await self._call("ISiteBookInfo", "SetMessageStack", params)
        if not _bool(result, "Success"):
            raise SupplierRejected("the supplier did not accept the acknowledgement")
