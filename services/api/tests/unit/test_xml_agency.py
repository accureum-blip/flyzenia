"""XML.Agency adapter against recorded-style SOAP responses (shapes from the v3.17 specification)."""

from datetime import date
from decimal import Decimal

import httpx
import pytest

from app.suppliers.base import (
    BookingPassenger,
    FlightSearchCriteria,
    OfferNotFound,
    SupplierPending,
    SupplierRejected,
    SupplierUnavailable,
)
from app.suppliers.registry import ADAPTERS
from app.suppliers.xml_agency import GENERIC_ERROR, XmlAgencyProvider, _decode_ref, supplier_message

C = 'xmlns="http://schemas.datacontract.org/2004/07/SiteCity.Common"'
AVIA = "http://schemas.datacontract.org/2004/07/SiteCity.Avia.Common.Avia"


def env(method: str, inner: str, ok: bool = True, code: int = -1, error: str = "") -> str:
    return (
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>'
        f'<{method}Response xmlns="http://tempuri.org/"><{method}Result '
        'xmlns:a="http://schemas.datacontract.org/2004/07/X" xmlns:i="http://www.w3.org/2001/XMLSchema-instance">'
        f"<Currency {C}>EUR</Currency><ErrorCode {C}>{code}</ErrorCode><ErrorString {C}>{error}</ErrorString>"
        f"<Success {C}>{'true' if ok else 'false'}</Success>{inner}"
        f"</{method}Result></{method}Response></s:Body></s:Envelope>"
    )


def seg(rph: int, num: str, dep: str, dfrom: str, arr: str, ato: str, minutes: int, bag: str = "Pieces",
        count: int = 1) -> str:
    carrier = num.split("-")[0]
    return (
        f"<b:OfferSegment><b:AirCraft>Embraer 190</b:AirCraft><b:Arrival><b:Date>{arr}</b:Date>"
        f"<b:Iata>{ato}</b:Iata></b:Arrival><b:Baggage><b:BaggageType>{bag}</b:BaggageType>"
        f"<b:Count>{count}</b:Count></b:Baggage><b:Departure><b:Date>{dep}</b:Date><b:Iata>{dfrom}</b:Iata>"
        f"</b:Departure><b:FlightClass>Econom</b:FlightClass><b:FlightMinutes>{minutes}</b:FlightMinutes>"
        f"<b:FlightNum>{num}</b:FlightNum><b:MarketingAirline>{carrier}</b:MarketingAirline>"
        f"<b:OperatingAirline>{carrier}</b:OperatingAirline><b:Rph>{rph}</b:Rph></b:OfferSegment>"
    )


def offers(segments: str, validating: str = "J2", pnr: str = "") -> str:
    p = f"<b:PNR>{pnr}</b:PNR>" if pnr else ""
    return (f'<a:Offers xmlns:b="{AVIA}"><b:OfferInfo><b:Hidden>false</b:Hidden>{p}<b:Rph>1</b:Rph>'
            f"<b:Segments>{segments}</b:Segments><b:ValidatingAirline>{validating}</b:ValidatingAirline>"
            "</b:OfferInfo></a:Offers>")


ROUND_TRIP = (seg(1, "J2-9020", "07.06.2030 23:10", "LED", "08.06.2030 03:45", "GYD", 215)
              + seg(2, "J2-9019", "15.06.2030 19:00", "GYD", "15.06.2030 22:10", "LED", 250))
CONNECTING = (seg(1, "UT-490", "07.06.2030 07:05", "LED", "07.06.2030 08:30", "VKO", 85, "NilSelect", 0)
              + seg(1, "UT-745", "07.06.2030 09:55", "VKO", "07.06.2030 14:00", "GYD", 185, "NilSelect", 0))

SEARCH = env("AeroSearch", (
    '<a:AirCompany xmlns:b="http://schemas.datacontract.org/2004/07/SiteCity.Common">'
    "<b:CodeValue><b:Code>J2</b:Code><b:Value>Azerbaijan Airlines</b:Value></b:CodeValue>"
    "<b:CodeValue><b:Code>UT</b:Code><b:Value>UTair</b:Value></b:CodeValue></a:AirCompany>"
    "<a:FlightData>"
    f"<a:FlightData><a:OfferCode>OFFER-RT</a:OfferCode>{offers(ROUND_TRIP)}<a:TotalPrice>994.55</a:TotalPrice>"
    "</a:FlightData>"
    f"<a:FlightData><a:OfferCode>OFFER-CX</a:OfferCode>{offers(CONNECTING, 'UT')}"
    "<a:TotalPrice>870.31</a:TotalPrice></a:FlightData>"
    "</a:FlightData><a:ResultCount>2</a:ResultCount><a:SearchGuid>b316ac16-guid</a:SearchGuid>"
))

PREBOOK = env("AeroPrebook", (
    f"<a:FullPrice>994.55</a:FullPrice><a:OfferCode>OFFER-RT</a:OfferCode>{offers(ROUND_TRIP)}"
    "<a:SearchGuid>b316ac16-guid</a:SearchGuid><a:Services/>"
    "<a:Tariffs>"
    "<a:ServiceInfo><a:AirCompany>J2</a:AirCompany><a:Id>50</a:Id><a:Name>Classic</a:Name>"
    "<a:Price>20.28</a:Price><a:Text>Refundable before flight for extra fee</a:Text><a:Type>Baggage</a:Type>"
    "</a:ServiceInfo>"
    "<a:ServiceInfo><a:AirCompany>J2</a:AirCompany><a:Id>48</a:Id><a:Name>Promo/Saver</a:Name>"
    "<a:Price>0</a:Price><a:Text>Not refundable</a:Text><a:Type>Baggage</a:Type></a:ServiceInfo>"
    "</a:Tariffs>"
))


def order(status: str, tickets: bool, cancellable: bool = True, deadline: str = "20.08.2099 20:43:00") -> str:
    pax = ("<c:Passengers><c:OfferPassenger><c:Guid>g1</c:Guid><c:TicketNumber>100000test</c:TicketNumber>"
           "</c:OfferPassenger></c:Passengers>") if tickets else ""
    return (
        '<a:OrderInfoData xmlns:b="http://x/OrderInfo.Responses">'
        f"<b:BookGuid>686ae051-guid</b:BookGuid><b:BookId>2228</b:BookId><b:BookingStatus>{status}</b:BookingStatus>"
        f"<b:Cancellable>{str(cancellable).lower()}</b:Cancellable><b:DeadLineDateUtc>{deadline}</b:DeadLineDateUtc>"
        f'<b:MultiGatesInfo xmlns:c="{AVIA}"><c:OfferInfo><c:OriginPnr>AFSADH</c:OriginPnr><c:PNR>SOQAPP</c:PNR>'
        f"{pax}</c:OfferInfo></b:MultiGatesInfo>"
        '<b:PaxDataList xmlns:c="http://x/Common"><c:PaxData><c:PassGuid>g1</c:PassGuid></c:PaxData></b:PaxDataList>'
        '<b:Price xmlns:c="http://x/Common"><c:Currency>EUR</c:Currency><c:Value>994.55</c:Value></b:Price>'
        "</a:OrderInfoData>"
    )


FAULT = (
    '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body><s:Fault><s:Code><s:Value>s:Sender'
    '</s:Value></s:Code><s:Reason><s:Text xml:lang="ru-RU">Login error</s:Text></s:Reason><s:Detail>'
    '<GenericException xmlns="http://schemas.datacontract.org/2004/07/Interfaces"><Code>13</Code>'
    "<Description>Login error</Description></GenericException></s:Detail></s:Fault></s:Body></s:Envelope>"
)

SETTINGS = {"base_url": "http://supplier.test/SiteCity", "api_login": "test", "device_id": "test",
            "currency": "EUR", "language": "EN"}
SECRETS = {"api_password": "test"}


class FakeSupplier:
    """Answers by SOAP action; records requests."""

    def __init__(self, answers: dict[str, list[tuple[int, str]] | tuple[int, str]]) -> None:
        self.answers = answers
        self.requests: list[tuple[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        action = request.headers["content-type"].split('action="')[1].rstrip('"').rsplit("/", 1)[-1]
        self.requests.append((action, request.content.decode()))
        answer = self.answers[action]
        status, body = answer.pop(0) if isinstance(answer, list) else answer
        return httpx.Response(status, content=body.encode())

    def actions(self) -> list[str]:
        return [a for a, _ in self.requests]


def provider(fake: FakeSupplier, **settings: object) -> XmlAgencyProvider:
    return XmlAgencyProvider("xmlagency", {**SETTINGS, **settings}, SECRETS, transport=httpx.MockTransport(fake))


CRITERIA = FlightSearchCriteria(origin="LED", destination="BAK", departure_date=date(2030, 6, 7),
                                return_date=date(2030, 6, 15), adults=2, children=1, infants=1)
PAX = [BookingPassenger("adult", "Ivan", "Petrov", date(1980, 10, 20), "male", "1212121212",
                        date(2031, 1, 1), "RU")]


async def test_search_builds_soap_request_and_normalises_offers():
    fake = FakeSupplier({"AeroSearch": (200, SEARCH)})
    result = await provider(fake, max_transfers=0, preferred_airlines="SU, LH").search(CRITERIA)

    action, body = fake.requests[0]
    assert action == "AeroSearch"
    for fragment in ("<a:ApiLogin>test</a:ApiLogin>", "<a:Adults>2</a:Adults>", "<a:Childs>1</a:Childs>",
                     "<a:Infants>1</a:Infants>", "<a:FlightClass>Econom</a:FlightClass>",
                     "<a:Date>07.06.2030</a:Date><a:IATAFrom>LED</a:IATAFrom><a:IATATo>BAK</a:IATATo>",
                     "<a:Date>15.06.2030</a:Date><a:IATAFrom>BAK</a:IATAFrom>",
                     "<a:MaxTransfers>0</a:MaxTransfers>", "<a:PreferedAirline>SU,LH</a:PreferedAirline>"):
        assert fragment in body

    assert [o.total_amount for o in result] == [Decimal("870.31"), Decimal("994.55")]   # cheapest first
    connecting, round_trip = result
    assert all(o.provider_code == "xmlagency" and o.currency == "EUR" for o in result)
    assert len(round_trip.journeys) == 2 and round_trip.journeys[1].origin == "GYD"
    assert round_trip.journeys[0].segments[0].flight_number == "J29020"
    assert round_trip.journeys[0].segments[0].carrier_name == "Azerbaijan Airlines"
    assert round_trip.fare.checked_bags == 1 and round_trip.validating_carrier == "J2"
    assert round_trip.passengers == {"adult": 2, "child": 1, "infant": 1}
    # one journey with a connection: 85 + 185 flying + 85 minutes at VKO
    assert len(connecting.journeys) == 1 and len(connecting.journeys[0].segments) == 2
    assert connecting.journeys[0].duration_minutes == 85 + 185 + 85
    assert connecting.fare.checked_bags == 0
    ref = _decode_ref(round_trip.offer_ref)
    assert ref["oc"] == "OFFER-RT" and ref["sg"] == "b316ac16-guid"


async def test_search_nothing_found_is_empty_and_fault_is_unavailable():
    assert await provider(FakeSupplier({"AeroSearch": (200, env("AeroSearch", "", ok=False, code=3))})
                          ).search(CRITERIA) == []
    with pytest.raises(SupplierUnavailable, match="Login error"):
        await provider(FakeSupplier({"AeroSearch": (500, FAULT)})).search(CRITERIA)
    with pytest.raises(SupplierUnavailable, match="not configured"):
        await XmlAgencyProvider("x", SETTINGS, {}).search(CRITERIA)


def test_error_wording_follows_spec():
    assert supplier_message(1001, "No seats in this class") == "No seats in this class"
    assert supplier_message(12, "internal detail") == GENERIC_ERROR


async def test_price_prebooks_and_selects_default_tariff():
    fake = FakeSupplier({"AeroSearch": (200, SEARCH), "AeroPrebook": (200, PREBOOK)})
    p = provider(fake)
    offer = (await p.search(CRITERIA))[1]
    priced = await p.price(offer.offer_ref)
    assert "<a:OfferCode>OFFER-RT</a:OfferCode><a:SearchGuid>b316ac16-guid</a:SearchGuid>" in fake.requests[1][1]
    assert priced.total_amount == Decimal("994.55")              # the zero-priced default tariff
    assert priced.fare.brand == "Promo/Saver" and priced.fare.refundable is False
    assert _decode_ref(priced.offer_ref)["t"] == [48]


async def test_price_rejected_offer_is_not_found():
    fake = FakeSupplier({"AeroSearch": (200, SEARCH),
                         "AeroPrebook": (200, env("AeroPrebook", "", ok=False, code=1005, error="Offer expired"))})
    p = provider(fake)
    offer = (await p.search(CRITERIA))[0]
    with pytest.raises(OfferNotFound, match="Offer expired"):
        await p.price(offer.offer_ref)


async def _priced(fake: FakeSupplier) -> str:
    p = provider(fake)
    return (await p.price((await p.search(CRITERIA))[1].offer_ref)).offer_ref


BOOKED = env("AeroBook", (
    "<a:BookGuid>686ae051-guid</a:BookGuid><a:BookId>2228</a:BookId><a:FullPrice>994.55</a:FullPrice>"
    + offers(ROUND_TRIP, pnr="QIOFEA")))


async def test_book_sends_passengers_and_stores_order_ids():
    fake = FakeSupplier({"AeroSearch": (200, SEARCH), "AeroPrebook": (200, PREBOOK),
                         "OrderInfo": (200, env("OrderInfo", "", ok=False)), "AeroBook": (200, BOOKED)})
    ref = await _priced(fake)
    booking = await provider(fake).book(ref, PAX, "lead@example.com", "FZ7Q2K", contact_phone="+441234")
    assert fake.actions()[-2:] == ["OrderInfo", "AeroBook"]   # recovery lookup by our reference first
    body = fake.requests[-1][1]
    for fragment in ("<a:ClientReference>FZ7Q2K</a:ClientReference>", "<b:AgeType>Adult</b:AgeType>",
                     "<b:BirthDay>20.10.1980</b:BirthDay>", "<b:BirthISO>RUS</b:BirthISO>",
                     "<b:GenderType>Male</b:GenderType>", "<b:DocumentExDate>01.01.2031</b:DocumentExDate>",
                     "<b:int>48</b:int>", "<a:Phone>+441234</a:Phone>"):
        assert fragment in body
    assert booking.supplier_reference == "QIOFEA" and booking.status == "confirmed"
    assert booking.meta["book_id"] == "2228" and booking.meta["book_guid"] == "686ae051-guid"
    assert booking.meta["price"] == "994.55"


async def test_book_with_price_increase_is_voided_and_rejected():
    dearer = BOOKED.replace("<a:FullPrice>994.55", "<a:FullPrice>1050.00")
    fake = FakeSupplier({"AeroSearch": (200, SEARCH), "AeroPrebook": (200, PREBOOK),
                         "OrderInfo": (200, env("OrderInfo", "", ok=False)), "AeroBook": (200, dearer),
                         "AnnulateBook": (200, env("AnnulateBook", ""))})
    ref = await _priced(fake)
    with pytest.raises(SupplierRejected, match="increased"):
        await provider(fake).book(ref, PAX, "lead@example.com", "FZ7Q2K")
    assert fake.actions()[-1] == "AnnulateBook"


async def test_book_is_idempotent_by_client_reference():
    fake = FakeSupplier({"AeroSearch": (200, SEARCH), "AeroPrebook": (200, PREBOOK),
                         "OrderInfo": (200, env("OrderInfo", order("OnBooking", tickets=False)))})
    ref = await _priced(fake)
    booking = await provider(fake).book(ref, PAX, "lead@example.com", "FZ7Q2K")
    assert "AeroBook" not in fake.actions()
    assert booking.meta["book_id"] == "2228" and booking.supplier_reference == "AFSADH"


async def test_book_requires_gender_and_birth_date():
    fake = FakeSupplier({"AeroSearch": (200, SEARCH), "AeroPrebook": (200, PREBOOK),
                         "OrderInfo": (200, env("OrderInfo", "", ok=False))})
    ref = await _priced(fake)
    with pytest.raises(SupplierRejected, match="gender"):
        await provider(fake).book(ref, [BookingPassenger("adult", "A", "B", date(1990, 1, 1), "unspecified")],
                                  "a@example.com", "R1")


META = {"book_id": "2228", "book_guid": "686ae051-guid", "price": "994.55", "currency": "EUR"}


async def test_ticket_confirms_and_returns_ticket_numbers():
    fake = FakeSupplier({"OrderInfo": (200, env("OrderInfo", order("OnBooking", tickets=False))),
                         "ConfirmBook": (200, env("ConfirmBook", order("Booked", tickets=True)))})
    booking = await provider(fake).ticket("QIOFEA", META)
    assert fake.actions() == ["OrderInfo", "ConfirmBook"]
    assert "<authInfo " in fake.requests[1][1] and "<a:Price>994.55</a:Price>" in fake.requests[1][1]
    assert booking.status == "ticketed" and booking.ticket_numbers == ["100000test"]


async def test_ticket_pending_and_already_ticketed():
    pending = FakeSupplier({"OrderInfo": (200, env("OrderInfo", order("WaitToBooking", tickets=False)))})
    with pytest.raises(SupplierPending):
        await provider(pending).ticket("QIOFEA", META)
    done = FakeSupplier({"OrderInfo": (200, env("OrderInfo", order("Booked", tickets=True)))})
    assert (await provider(done).ticket("QIOFEA", META)).ticket_numbers == ["100000test"]
    assert done.actions() == ["OrderInfo"]                    # never confirms (charges) twice
    with pytest.raises(SupplierRejected, match="order id"):
        await provider(done).ticket("QIOFEA", {})


async def test_cancel_voids_within_deadline_only():
    ok = FakeSupplier({"OrderInfo": (200, env("OrderInfo", order("Booked", tickets=True))),
                       "AnnulateBook": (200, env("AnnulateBook", ""))})
    result = await provider(ok).cancel("QIOFEA", META)
    assert result.cancelled and result.refund_amount == Decimal("994.55") and result.penalty_amount == 0
    assert ok.actions() == ["OrderInfo", "AnnulateBook"]

    late = FakeSupplier({"OrderInfo": (200, env("OrderInfo", order("Booked", True, deadline="01.01.2020 10:00:00")))})
    with pytest.raises(SupplierRejected, match="deadline"):
        await provider(late).cancel("QIOFEA", META)
    locked = FakeSupplier({"OrderInfo": (200, env("OrderInfo", order("Booked", True, cancellable=False)))})
    with pytest.raises(SupplierRejected, match="can no longer be voided"):
        await provider(locked).cancel("QIOFEA", META)


async def test_messages_parse_schedule_changes():
    stack = env("GetMessageStack", (
        "<a:Messages><a:MessageStack><a:BookId>2228</a:BookId><a:Comment>Schedule changed</a:Comment>"
        "<a:Date>2024-03-06T14:57:55</a:Date><a:Id>339358</a:Id><a:Segments><a:NewSegments><a:MessageStackSegment>"
        "<a:Arrival><b:Date xmlns:b='x'>31.03.2024 17:05</b:Date><b:Iata xmlns:b='x'>LCA</b:Iata></a:Arrival>"
        "<a:Departure><b:Date xmlns:b='x'>31.03.2024 16:00</b:Date><b:Iata xmlns:b='x'>TLV</b:Iata></a:Departure>"
        "<a:FlightNum>LY-5141</a:FlightNum></a:MessageStackSegment></a:NewSegments></a:Segments>"
        "<a:Type>ScheduleChange</a:Type></a:MessageStack></a:Messages>"))
    fake = FakeSupplier({"GetMessageStack": (200, stack), "SetMessageStack": (200, env("SetMessageStack", ""))})
    p = provider(fake)
    [m] = await p.messages()
    assert m["id"] == 339358 and m["type"] == "ScheduleChange" and m["book_id"] == "2228"
    assert m["new_segments"][0] == {"flight": "LY-5141", "from": "TLV", "to": "LCA", "departure": "31.03.2024 16:00",
                                    "arrival": "31.03.2024 17:05", "status": ""}
    await p.ack_messages([339358])
    assert "<a:int>339358</a:int>" in fake.requests[-1][1]


async def test_check_falls_back_to_test_search_when_balance_unavailable():
    fake = FakeSupplier({"GetCompanyBalance": (200, env("GetCompanyBalance", "", ok=False, code=5)),
                         "AeroSearch": (200, SEARCH)})
    message = await provider(fake).check()
    assert message.startswith("Connected. Test search") and "returned 2 offers" in message
    assert "<a:IATAFrom>MOW</a:IATAFrom><a:IATATo>LED</a:IATATo>" in fake.requests[1][1]


def test_adapter_catalogue_splits_secrets():
    info = ADAPTERS["xml_agency"]
    settings, secrets = info.split({"api_login": "agency1", "api_password": "s3cret", "max_transfers": "1",
                                    "token_guid": "", "unknown": "x"})
    assert settings == {"api_login": "agency1", "max_transfers": 1}
    assert secrets == {"api_password": "s3cret"}
