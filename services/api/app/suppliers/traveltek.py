"""Traveltek cruise adapter: the Traveltek Fusion JSON API (docs/AGENCY_CRM.md, part G).

Flow, as in Traveltek's Fusion documentation:
  token.pl            OAuth client-credentials token from the API username and password (cached until expiry)
  cruiseresults.pl    sailings for a date window; we keep those embarking at the searched port for the asked
                      number of nights and offer one result per cabin type (inside, ocean view, balcony, suite)
                      from each sailing's cheapest prices
  cruisecabingrades.pl  the cabin grades of one sailing: the cheapest grade of the offer's cabin type is priced,
                      with the line's deposit and balance due date. The line assigns the cabin number.
  basketadd.pl + book.pl  hold the grade in a basket, then book it with the guests and the contact
  cancelbooking.pl    ask Traveltek to cancel; cruise lines keep the deposit until the balance date and the
                      whole fare after it, unless the answer gives an amount

Every call carries the site id (sid) Traveltek gives the agency. Answers are read defensively: field names vary
by API version and line, so the mapping must be checked against Traveltek's test site before going live.
Bookings are remembered in Redis by our booking reference, so a retried booking job does not book twice.
"""

import base64
import json
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from redis.asyncio import Redis

from app.suppliers.base import (
    BookingPassenger,
    CancellationResult,
    OfferNotFound,
    SupplierBooking,
    SupplierRejected,
    SupplierUnavailable,
)
from app.suppliers.products import Product, ProductOffer, ProductSearchCriteria

HTTP_TIMEOUT = 60.0
OFFER_TTL = timedelta(minutes=20)
# Cabin types as Traveltek names the cheapest price of each on a sailing.
CABIN_TYPES = {"inside": "Inside", "oceanview": "Ocean view", "outside": "Ocean view", "balcony": "Balcony",
               "suite": "Suite"}


def _list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _dec(value: Any) -> Decimal:
    if isinstance(value, Mapping):
        value = value.get("price") or value.get("amount")
    try:
        return Decimal(str(value)) if value not in (None, "") else Decimal(0)
    except InvalidOperation:
        return Decimal(0)


def _date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _first(obj: Mapping[str, Any], *keys: str) -> Any:
    for k in keys:
        if obj.get(k) not in (None, ""):
            return obj[k]
    return None


def _port(value: Any) -> tuple[str, str]:
    """(code, name) of a port given as an object or a plain name."""
    if isinstance(value, Mapping):
        return str(value.get("code") or value.get("id") or "").upper(), str(value.get("name") or "")
    return "", str(value or "")


def _encode(spec: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(spec, sort_keys=True).encode()).decode().rstrip("=")


def _decode(ref: str) -> dict[str, Any]:
    try:
        spec = json.loads(base64.urlsafe_b64decode(ref + "=" * (-len(ref) % 4)))
    except (ValueError, json.JSONDecodeError) as exc:
        raise OfferNotFound("unknown offer") from exc
    if not isinstance(spec, dict) or not spec.get("cid"):
        raise OfferNotFound("unknown offer")
    return spec


class TraveltekProvider:
    product: Product = "cruise"

    def __init__(self, code: str, settings: Mapping[str, Any], secrets: Mapping[str, Any], redis: Redis | None,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.code = code
        self.base_url = str(settings.get("base_url") or "").rstrip("/")
        self.sid = str(settings.get("sid") or "")
        self.currency = str(settings.get("currency") or "GBP")
        self.max_offers = int(settings.get("max_offers") or 40)
        self.username = str(secrets.get("username") or "")
        self.password = str(secrets.get("password") or "")
        self.redis = redis
        self._transport = transport
        self._token: tuple[str, datetime] | None = None

    # ------------------------------------------------------------ transport
    async def _http(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, transport=self._transport) as client:
                return await client.request(method, f"{self.base_url}/{path}", **kwargs)
        except httpx.HTTPError as exc:
            raise SupplierUnavailable(f"{self.code}: {type(exc).__name__}") from exc

    async def _access_token(self) -> str:
        if not self.base_url or not self.sid or not self.username or not self.password:
            raise SupplierUnavailable(f"{self.code}: the Traveltek URL, site id, username and password are not set")
        now = datetime.now(UTC)
        if self._token and self._token[1] > now:
            return self._token[0]
        key = f"traveltek:{self.code}:token"
        if self.redis is not None and (cached := await self.redis.get(key)):
            token, expires = json.loads(cached)
            if datetime.fromisoformat(expires) > now:
                self._token = (token, datetime.fromisoformat(expires))
                return str(token)
        response = await self._http("POST", "token.pl", auth=(self.username, self.password),
                                    data={"grant_type": "client_credentials", "scope": "portal"})
        if response.status_code in (400, 401, 403):
            raise SupplierUnavailable(f"{self.code}: Traveltek refused the API username or password")
        if response.status_code >= 400:
            raise SupplierUnavailable(f"{self.code}: token HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise SupplierUnavailable(f"{self.code}: token answer is not JSON") from exc
        token = data.get("access_token")
        if not token:
            raise SupplierUnavailable(f"{self.code}: Traveltek did not return a token")
        expires_at = now + timedelta(seconds=max(int(data.get("expires_in") or 3600) - 60, 60))
        self._token = (str(token), expires_at)
        if self.redis is not None:
            await self.redis.set(key, json.dumps([token, expires_at.isoformat()]),
                                 ex=int((expires_at - now).total_seconds()))
        return str(token)

    async def _call(self, method: str, path: str, params: Mapping[str, Any], *,
                    gone: type[SupplierRejected] = SupplierRejected) -> dict[str, Any]:
        token = await self._access_token()
        args: dict[str, Any] = {"headers": {"Authorization": f"Bearer {token}", "Accept": "application/json"}}
        query = {"sid": self.sid, **{k: v for k, v in params.items() if v is not None}}
        if method == "GET":
            args["params"] = query
        else:
            args["json"] = query
        response = await self._http(method, path, **args)
        if response.status_code in (401, 403):
            self._token = None
            if self.redis is not None:
                await self.redis.delete(f"traveltek:{self.code}:token")
            raise SupplierUnavailable(f"{self.code}: Traveltek refused the token ({response.status_code})")
        if response.status_code == 429 or response.status_code >= 500:
            raise SupplierUnavailable(f"{self.code}: HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise SupplierUnavailable(f"{self.code}: HTTP {response.status_code}, response is not JSON") from exc
        if not isinstance(data, Mapping):
            data = {"results": data}
        errors = _list(data.get("errors") or data.get("error"))
        if errors or response.status_code >= 400:
            first = errors[0] if errors else None
            text = (first.get("message") or first.get("text") if isinstance(first, Mapping) else first) or (
                f"the supplier refused the request (HTTP {response.status_code})")
            raise gone(str(text))
        return dict(data)

    # --------------------------------------------------------------- search
    def _offer(self, spec: dict[str, Any]) -> ProductOffer:
        start = date.fromisoformat(spec["s"])
        nights = int(spec["n"])
        deposit = _dec(spec.get("dep")) if spec.get("dep") else None
        balance_due = _date(spec.get("due"))
        total = _dec(spec["t"])
        if deposit is not None and (deposit <= 0 or deposit >= total or balance_due is None
                                    or balance_due <= datetime.now(UTC).date()):
            deposit, balance_due = None, None    # pay in full
        if deposit is not None and balance_due is not None:
            # No amounts: the supplier's figures are in its currency, before our markup.
            policy = (f"The deposit is non-refundable; the balance is due by {balance_due:%d %b %Y}. After that "
                      "the cruise line keeps the whole fare if you cancel")
        else:
            policy = "Paid in full; the cruise line's cancellation charges apply, up to the whole fare"
        grade = spec.get("grade_name")
        details: dict[str, Any] = {k: v for k, v in {
            "ship": spec.get("ship"), "line": spec.get("line"), "cabin": spec.get("cabin"), "grade": grade,
            "nights": nights, "embark": spec.get("port_name") or spec["l"], "itinerary": spec.get("ports"),
            "cabin_number": "Assigned by the cruise line",
        }.items() if v not in (None, "")}
        return ProductOffer(
            provider_code=self.code, offer_ref=_encode(spec), product="cruise",
            name=f"{spec.get('ship') or 'Cruise'}: {spec.get('title') or ''}".rstrip(": "),
            category=" · ".join(str(x) for x in (spec.get("cabin"), grade, spec.get("line")) if x),
            location=spec["l"], location_name=str(spec.get("port_name") or spec["l"]),
            start_at=datetime.combine(start, time(17), UTC),
            end_at=datetime.combine(start + timedelta(days=nights), time(8), UTC),
            currency=spec["c"], total_amount=total, taxes_amount=_dec(spec.get("tax")),
            guests={"adult": int(spec["a"]), **({"child": int(spec["ch"])} if int(spec.get("ch") or 0) else {})},
            refundable=False, cancellation_policy=policy, expires_at=datetime.now(UTC) + OFFER_TTL,
            features=[f for f in ("Full board", "Cabin assigned by the line") if f], details=details,
            deposit_amount=deposit, balance_due=balance_due)

    async def search(self, criteria: ProductSearchCriteria) -> list[ProductOffer]:
        nights = (criteria.end_date - criteria.start_date).days
        params = {"startdate": criteria.start_date.isoformat(),
                  "enddate": (criteria.start_date + timedelta(days=3)).isoformat(),
                  "minnights": nights, "maxnights": nights, "adults": criteria.adults,
                  "children": criteria.children or None,
                  "childages": ",".join(str(a) for a in criteria.child_ages) or None,
                  "currency": self.currency}
        data = await self._call("GET", "cruiseresults.pl", params)
        offers: list[ProductOffer] = []
        port_wanted = criteria.location.upper()
        for r in _list(data.get("results")):
            if not isinstance(r, Mapping):
                continue
            code, name = _port(_first(r, "embarkport", "startport", "embarkation"))
            if port_wanted not in (code, name.upper()) and not name.upper().startswith(port_wanted):
                continue
            sailing = _date(_first(r, "startdate", "saildate", "sailingdate"))
            if sailing is None or int(_first(r, "nights", "duration") or 0) != nights:
                continue
            ship = r.get("ship")
            line = r.get("line")
            base = {
                "cid": str(_first(r, "codetocruiseid", "id")), "rno": _first(r, "resultno", "resultid"),
                "sk": data.get("sessionkey") or data.get("searchkey"), "l": criteria.location, "s": sailing.isoformat(),
                "n": nights, "a": criteria.adults, "ch": criteria.children, "ages": list(criteria.child_ages),
                "title": _first(r, "name", "title"), "port_name": name or criteria.location,
                "ship": ship.get("name") if isinstance(ship, Mapping) else (ship or r.get("shipname")),
                "line": line.get("name") if isinstance(line, Mapping) else (line or r.get("linename")),
                "ports": ", ".join(_port(p)[1] for p in _list(r.get("ports")) if _port(p)[1]) or None,
            }
            if not base["cid"] or base["cid"] == "None":
                continue
            nested = r.get("cheapest")
            prices: Mapping[str, Any] = nested if isinstance(nested, Mapping) else {
                k[len("cheapest"):]: v for k, v in r.items() if k.startswith("cheapest") and k != "cheapestprice"}
            for kind, price in prices.items():
                cabin = CABIN_TYPES.get(str(kind).lower())
                total = _dec(price)
                if cabin is None or total <= 0:
                    continue
                spec = {**base, "type": str(kind).lower(), "cabin": cabin, "t": str(total),
                        "c": str(r.get("currency") or self.currency)}
                offers.append(self._offer(spec))
        offers.sort(key=lambda o: o.total_amount)
        return offers[: self.max_offers]

    async def price(self, offer_ref: str) -> ProductOffer:
        spec = _decode(offer_ref)
        data = await self._call("GET", "cruisecabingrades.pl", {
            "sessionkey": spec.get("sk"), "codetocruiseid": spec["cid"], "resultno": spec.get("rno"),
            "adults": spec["a"], "children": spec.get("ch") or None,
            "childages": ",".join(str(a) for a in spec.get("ages") or []) or None}, gone=OfferNotFound)
        grades = []
        for g in _list(data.get("grades") or data.get("results")):
            if not isinstance(g, Mapping):
                continue
            kind = str(_first(g, "cabintype", "type") or "").lower().replace(" ", "")
            total = _dec(_first(g, "price", "fare", "total"))
            if CABIN_TYPES.get(kind) == spec["cabin"] and total > 0 and str(g.get("available", "Y")).upper() != "N":
                grades.append((total, g))
        if not grades:
            raise OfferNotFound("no cabins of this type are left on this sailing")
        total, g = min(grades, key=lambda x: x[0])
        return self._offer({
            **spec, "t": str(total), "c": str(g.get("currency") or spec["c"]),
            "grade": _first(g, "gradeno", "code", "id"), "grade_name": _first(g, "name", "description"),
            "rate": _first(g, "ratecode", "farecode"), "tax": str(_dec(_first(g, "taxes", "portcharges"))),
            "dep": str(_dec(_first(g, "deposit", "depositamount"))) if _first(g, "deposit", "depositamount") else None,
            "due": _first(g, "balancedue", "balanceduedate", "finalpaymentdate")})

    # ----------------------------------------------------------------- booking
    def _key(self, client_reference: str) -> str:
        return f"traveltek:{self.code}:book:{client_reference}"

    async def book(self, offer_ref: str, passengers: list[BookingPassenger], contact_email: str,
                   client_reference: str, contact_phone: str | None = None) -> SupplierBooking:
        existing = await self.retrieve(client_reference)
        if existing is not None:
            return existing
        spec = _decode(offer_ref)
        if not spec.get("grade"):
            spec = _decode((await self.price(offer_ref)).offer_ref)
        basket = await self._call("POST", "basketadd.pl", {
            "sessionkey": spec.get("sk"), "codetocruiseid": spec["cid"], "resultno": spec.get("rno"),
            "gradeno": spec["grade"], "ratecode": spec.get("rate"), "type": "cruise"}, gone=SupplierRejected)
        basket_key = _first(basket, "basketkey", "basketid", "sessionkey") or spec.get("sk")
        lead = next((p for p in passengers if p.passenger_type == "adult"), passengers[0])
        guests = [{"title": "", "firstname": p.given_name, "lastname": p.family_name,
                   "dob": p.date_of_birth.isoformat() if p.date_of_birth else None,
                   "gender": {"male": "M", "female": "F"}.get(str(p.gender or ""), None),
                   "nationality": p.nationality, "paxtype": "child" if p.passenger_type == "child" else "adult"}
                  for p in passengers]
        answer = await self._call("POST", "book.pl", {
            "basketkey": basket_key, "agentref": client_reference,
            "contact": {"firstname": lead.given_name, "lastname": lead.family_name, "email": contact_email,
                        "telephone": contact_phone},
            "passengers": guests, "paymenttype": "deposit" if spec.get("dep") else "full"}, gone=SupplierRejected)
        reference = _first(answer, "bookingreference", "bookingref", "portfolioid", "reference")
        if not reference:
            raise SupplierRejected("Traveltek did not confirm the booking")
        meta = {"guests": len(passengers), "total": spec["t"], "currency": spec["c"], "deposit": spec.get("dep"),
                "balance_due": spec.get("due"), "line_reference": _first(answer, "linereference", "supplierref")}
        booking = SupplierBooking(str(reference), "confirmed", meta=meta)
        if self.redis is not None:
            await self.redis.set(self._key(client_reference),
                                 json.dumps({"ref": booking.supplier_reference, "meta": meta}), ex=86400 * 600)
        return booking

    async def retrieve(self, client_reference: str) -> SupplierBooking | None:
        if self.redis is None:
            return None
        raw = await self.redis.get(self._key(client_reference))
        if raw is None:
            return None
        saved = json.loads(raw)
        return SupplierBooking(saved["ref"], "confirmed", meta=saved["meta"])

    async def ticket(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> SupplierBooking:
        """Paid in full: our cruise voucher carries the booking reference, one per guest; the line's own e-docs
        follow from the line nearer sailing."""
        guests = int((meta or {}).get("guests") or 1)
        return SupplierBooking(supplier_reference, "ticketed",
                               [f"{supplier_reference}-{n}" for n in range(1, guests + 1)], dict(meta or {}))

    async def cancel(self, supplier_reference: str, meta: Mapping[str, Any] | None = None) -> CancellationResult:
        meta = meta or {}
        answer = await self._call("POST", "cancelbooking.pl", {"bookingreference": supplier_reference})
        total = _dec(meta.get("total"))
        charge = _first(answer, "cancellationcharge", "penalty", "cancelfee")
        if charge is not None:
            penalty = _dec(charge)
        else:
            due = _date(meta.get("balance_due"))
            before_balance = due is not None and datetime.now(UTC).date() < due and meta.get("deposit")
            penalty = _dec(meta.get("deposit")) if before_balance else total
        penalty = min(penalty, total)
        status = str(_first(answer, "status", "result") or "cancelled").lower()
        return CancellationResult(cancelled=status in ("cancelled", "ok", "success", "true"),
                                  refund_amount=total - penalty, penalty_amount=penalty,
                                  currency=str(meta.get("currency") or self.currency))

    async def check(self) -> str:
        await self._access_token()
        start = datetime.now(UTC).date() + timedelta(days=90)
        data = await self._call("GET", "cruiseresults.pl", {
            "startdate": start.isoformat(), "enddate": (start + timedelta(days=7)).isoformat(), "adults": 2})
        return f"Traveltek answered: {len(_list(data.get('results')))} sailings in a week, 90 days out"
