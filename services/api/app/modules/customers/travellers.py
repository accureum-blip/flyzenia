"""Saved travellers on a customer profile, shared by the agent desk and the storefront's own accounts.

Passport / ID numbers are encrypted before storage; only the last four characters are ever returned.
"""

from typing import Any
from uuid import UUID

from pydantic import ValidationError

from app.core.crypto import decrypt_pii, encrypt_pii, last4
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.modules.agency.schemas import TravellerIn, TravellerOut
from app.modules.bookings.schemas import PassengerIn, SavedTravellerRef

MAX_TRAVELLERS = 50

TRAVELLER_SQL = """
    select id, title, given_name, family_name, date_of_birth, gender::text as gender, nationality, document_type,
           case when document_number_last4 is null then null else '•••• ' || document_number_last4 end
             as document_number_masked,
           document_expiry, document_country
    from public.travellers
"""


async def list_travellers(uow: UnitOfWork, customer_id: UUID) -> list[TravellerOut]:
    async with uow.system():
        rows = (await uow.execute(f"{TRAVELLER_SQL} where customer_id = :c order by family_name, given_name",
                                  {"c": customer_id})).all()
    return [TravellerOut(**r._mapping) for r in rows]


async def insert_traveller(uow: UnitOfWork, customer_id: UUID, data: TravellerIn) -> UUID:
    async with uow.system():
        traveller_id: UUID = (await uow.execute(
            """insert into public.travellers
                 (customer_id, title, given_name, family_name, date_of_birth, gender, nationality, document_type,
                  document_number_enc, document_number_last4, document_expiry, document_country)
               values (:c, :title, :given, :family, :dob, cast(:gender as public.gender), :nat, :dt, :enc, :l4,
                       :exp, :dc) returning id""",
            {"c": customer_id, "title": data.title, "given": data.given_name.strip(),
             "family": data.family_name.strip(), "dob": data.date_of_birth, "gender": data.gender,
             "nat": data.nationality, "dt": data.document_type, "enc": encrypt_pii(data.document_number),
             "l4": last4(data.document_number), "exp": data.document_expiry,
             "dc": data.document_country})).scalar_one()
    return traveller_id


async def check_room(uow: UnitOfWork, customer_id: UUID) -> None:
    async with uow.system():
        count = (await uow.execute("select count(*) from public.travellers where customer_id = :c",
                                   {"c": customer_id})).scalar_one()
    if count >= MAX_TRAVELLERS:
        raise Conflict(f"A customer can have at most {MAX_TRAVELLERS} saved travellers")


async def update_traveller(uow: UnitOfWork, customer_id: UUID, traveller_id: UUID, data: TravellerIn) -> None:
    """Replace a traveller's details. An omitted document number keeps the stored one."""
    keep_document = data.document_number is None
    async with uow.system():
        updated = (await uow.execute(
            """update public.travellers set title = :title, given_name = :given, family_name = :family,
                      date_of_birth = :dob, gender = cast(:gender as public.gender), nationality = :nat,
                      document_type = :dt, document_expiry = :exp, document_country = :dc,
                      document_number_enc = case when :keep then document_number_enc else :enc end,
                      document_number_last4 = case when :keep then document_number_last4 else :l4 end
               where id = :id and customer_id = :c returning id""",
            {"title": data.title, "given": data.given_name.strip(), "family": data.family_name.strip(),
             "dob": data.date_of_birth, "gender": data.gender, "nat": data.nationality, "dt": data.document_type,
             "exp": data.document_expiry, "dc": data.document_country, "keep": keep_document,
             "enc": encrypt_pii(data.document_number), "l4": last4(data.document_number), "id": traveller_id,
             "c": customer_id})).first()
    if updated is None:
        raise NotFound("Traveller not found")


async def delete_traveller(uow: UnitOfWork, customer_id: UUID, traveller_id: UUID) -> None:
    async with uow.system():
        deleted = (await uow.execute("delete from public.travellers where id = :id and customer_id = :c returning id",
                                     {"id": traveller_id, "c": customer_id})).first()
    if deleted is None:
        raise NotFound("Traveller not found")


async def resolve_passengers(uow: UnitOfWork, customer_id: UUID | None,
                             entries: list[PassengerIn | SavedTravellerRef]) -> list[PassengerIn]:
    """Expand saved-traveller references into full passengers (decrypting the stored document number)."""
    out: list[PassengerIn] = []
    for entry in entries:
        if isinstance(entry, PassengerIn):
            out.append(entry)
            continue
        t: Any = None
        if customer_id is not None:
            async with uow.system():
                t = (await uow.execute(
                    """select title, given_name, family_name, date_of_birth, gender::text as gender, nationality,
                              document_type, document_number_enc, document_expiry, document_country
                       from public.travellers where id = :id and customer_id = :c""",
                    {"id": entry.traveller_id, "c": customer_id})).first()
        if t is None:
            raise NotFound("Saved traveller not found for this customer")
        try:
            out.append(PassengerIn(
                passenger_type=entry.passenger_type, title=t.title, given_name=t.given_name,
                family_name=t.family_name, date_of_birth=t.date_of_birth, gender=t.gender, nationality=t.nationality,
                document_type=t.document_type, document_number=decrypt_pii(t.document_number_enc),
                document_expiry=t.document_expiry, document_country=t.document_country))
        except ValidationError as exc:
            problem = exc.errors()[0]["msg"].removeprefix("Value error, ")
            raise Unprocessable(f"Saved traveller {t.given_name} {t.family_name}: {problem}") from exc
    return out


async def save_new_travellers(uow: UnitOfWork, customer_id: UUID, passengers: list[PassengerIn]) -> int:
    """Add passengers not already saved (same names and date of birth); stops quietly at the limit."""
    async with uow.system():
        existing = {(r.given_name.lower(), r.family_name.lower(), r.date_of_birth) for r in await uow.execute(
            "select given_name, family_name, date_of_birth from public.travellers where customer_id = :c",
            {"c": customer_id})}
    added = 0
    for px in passengers:
        key = (px.given_name.strip().lower(), px.family_name.strip().lower(), px.date_of_birth)
        if key in existing or len(existing) >= MAX_TRAVELLERS:
            continue
        existing.add(key)
        await insert_traveller(uow, customer_id, TravellerIn(**px.model_dump(exclude={"passenger_type"})))
        added += 1
    return added
