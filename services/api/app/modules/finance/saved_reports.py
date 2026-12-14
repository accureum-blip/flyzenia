"""Saved reports: a report with its settings kept under a name, optionally emailed weekly or monthly (blueprint §15).

Any signed-in user may save the reports they can already run:
  sales, suppliers   platform staff with reports.read (sales can be narrowed to one channel or brand)
  partner_sales      partner users with reports.read somewhere in their organisation (their own scope)
  brand_sales        a white-label brand's admins (or staff) for that brand
Saving runs the report once, so a report the user may not run cannot be saved. The `reports.scheduled` job (daily,
07:00 UTC) emails due reports — weekly ones on Mondays, monthly ones on the 1st — to their owner, running each with
the owner's permissions at that moment; a report the owner can no longer run is skipped and the error kept.
"""

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator

from app.core.auth import CurrentPrincipal, Principal
from app.core.config import get_settings
from app.core.db import UnitOfWork, Uow
from app.core.errors import AppError, Forbidden, NotFound
from app.core.jobs import job
from app.core.logging import get_logger
from app.core.permissions import require_permission
from app.core.runtime import runtime
from app.modules.finance import reports
from app.modules.notifications.service import queue_email

router = APIRouter(prefix="/v1/reports/saved", tags=["reports"])
log = get_logger(__name__)

Report = Literal["sales", "suppliers", "partner_sales", "brand_sales"]
Range = Literal["last_7_days", "last_30_days", "month_to_date", "last_month"]
Schedule = Literal["none", "weekly", "monthly"]
GROUPS: dict[str, tuple[str, ...]] = {
    "sales": ("channel", "partner", "provider", "product", "route", "day", "month"),
    "suppliers": (),
    "partner_sales": ("agent", "branch", "customer", "day", "month"),
    "brand_sales": ("route", "day", "month", "product"),
}
PAGES = {"sales": "/reports", "suppliers": "/reports", "partner_sales": "/company/reports",
         "brand_sales": "/brand/reports"}


class SavedReportIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    report: Report
    group_by: str | None = Field(None, description="Grouping, as on the report page")
    channel: str | None = Field(None, max_length=20, description="sales: one channel only")
    tenant_id: UUID | None = Field(None, description="sales: one brand only; brand_sales: the brand (required)")
    product: Literal["flight", "hotel", "car", "cruise"] | None = Field(None, description="sales, brand_sales: "
                                                                                          "one product only")
    date_range: Range = "last_month"
    schedule: Schedule = "none"

    @model_validator(mode="after")
    def _valid(self) -> "SavedReportIn":
        groups = GROUPS[self.report]
        if groups and (self.group_by or groups[0]) not in groups:
            raise ValueError(f"group_by must be one of {', '.join(groups)}")
        if self.report == "brand_sales" and self.tenant_id is None:
            raise ValueError("brand_sales needs tenant_id")
        return self


class SavedReportUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=120)
    date_range: Range | None = None
    schedule: Schedule | None = None


class SavedReportOut(BaseModel):
    id: UUID
    name: str
    report: Report
    params: dict[str, Any]
    date_range: Range
    schedule: Schedule
    last_sent_at: datetime | None
    last_error: str | None
    created_at: datetime


def period(date_range: str, today: date) -> tuple[date, date]:
    if date_range == "last_7_days":
        return today - timedelta(days=7), today - timedelta(days=1)
    if date_range == "last_30_days":
        return today - timedelta(days=30), today - timedelta(days=1)
    if date_range == "month_to_date":
        return today.replace(day=1), today
    end = today.replace(day=1) - timedelta(days=1)
    return end.replace(day=1), end


def due(schedule: str, today: date) -> bool:
    return (schedule == "weekly" and today.weekday() == 0) or (schedule == "monthly" and today.day == 1)


async def run(uow: UnitOfWork, report: str, params: dict[str, Any], date_from: date, date_to: date) -> list[Any]:
    """The report's rows, with the permission checks of its page (as the caller)."""
    group = params.get("group_by") or (GROUPS[report][0] if GROUPS[report] else None)
    if report in ("sales", "suppliers"):
        await require_permission(uow, "reports.read")
        if report == "suppliers":
            return await reports.suppliers(uow, date_from, date_to)
        tenant = UUID(params["tenant_id"]) if params.get("tenant_id") else None
        return await reports.sales(uow, str(group), date_from, date_to, channel=params.get("channel"),
                                   tenant_id=tenant, product=params.get("product"))
    if report == "brand_sales":
        from app.modules.whitelabel import brands

        tenant_id = UUID(params["tenant_id"])
        await brands.require_brand(uow, tenant_id, "reports.read", staff_permission="reports.read")
        return await reports.sales(uow, str(group), date_from, date_to, tenant_id=tenant_id,
                                   product=params.get("product"))
    from app.modules.agency.access import load_agent

    return await reports.partner_sales(uow, await load_agent(uow), str(group), date_from, date_to)


def as_text(report: str, rows: list[Any], limit: int = 20) -> str:
    if not rows:
        return "  No bookings in this period."
    lines = []
    for r in rows[:limit]:
        if report == "suppliers":
            lines.append(f"  {r.provider_code:<14} {r.currency}  {r.bookings:>5} bookings  {r.ticketed:>5} ticketed  "
                         f"cost {r.supplier_cost:,.2f}")
        else:
            lines.append(f"  {r.label[:28]:<28} {r.currency}  {r.bookings:>5} bookings  sales {r.sales:,.2f}")
    if len(rows) > limit:
        lines.append(f"  … and {len(rows) - limit} more rows in the console")
    return "\n".join(lines)


def _out(r: Any) -> SavedReportOut:
    return SavedReportOut(**r._mapping)


async def _mine(uow: UnitOfWork, report_id: UUID, user_id: UUID) -> Any:
    async with uow.system():
        r = (await uow.execute("select * from public.saved_reports where id = :id and owner_user_id = :u",
                               {"id": report_id, "u": user_id})).first()
    if r is None:
        raise NotFound("Saved report not found")
    return r


@router.get("", response_model=list[SavedReportOut], summary="My saved reports")
async def list_saved(principal: CurrentPrincipal, uow: Uow) -> list[SavedReportOut]:
    async with uow.system():
        rows = await uow.execute("select * from public.saved_reports where owner_user_id = :u order by created_at",
                                 {"u": principal.user_id})
        return [_out(r) for r in rows]


@router.post("", status_code=201, response_model=SavedReportOut, summary="Save a report (and optionally schedule it)")
async def create_saved(body: SavedReportIn, principal: CurrentPrincipal, uow: Uow) -> SavedReportOut:
    params = body.model_dump(mode="json", include={"group_by", "channel", "tenant_id", "product"}, exclude_none=True)
    await run(uow, body.report, params, *period(body.date_range, datetime.now(UTC).date()))   # may raise 403
    async with uow.system():
        count = (await uow.execute("select count(*) from public.saved_reports where owner_user_id = :u",
                                   {"u": principal.user_id})).scalar_one()
        if count >= 50:
            raise Forbidden("You can keep at most 50 saved reports", extra={"code": "too_many"})
        r = (await uow.execute(
            """insert into public.saved_reports (owner_user_id, name, report, params, date_range, schedule)
               values (:u, :n, :r, cast(:p as jsonb), :d, :s) returning *""",
            {"u": principal.user_id, "n": body.name.strip(), "r": body.report, "p": json.dumps(params),
             "d": body.date_range, "s": body.schedule})).one()
    return _out(r)


@router.patch("/{report_id}", response_model=SavedReportOut, summary="Rename, change the range or schedule")
async def update_saved(report_id: UUID, body: SavedReportUpdate, principal: CurrentPrincipal,
                       uow: Uow) -> SavedReportOut:
    await _mine(uow, report_id, principal.user_id)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    async with uow.system():
        r = (await uow.execute(
            """update public.saved_reports set name = coalesce(:n, name), date_range = coalesce(:d, date_range),
                      schedule = coalesce(:s, schedule), last_error = null
               where id = :id returning *""",
            {"n": changes.get("name"), "d": changes.get("date_range"), "s": changes.get("schedule"),
             "id": report_id})).one()
    return _out(r)


@router.delete("/{report_id}", status_code=204, summary="Delete a saved report")
async def delete_saved(report_id: UUID, principal: CurrentPrincipal, uow: Uow) -> None:
    await _mine(uow, report_id, principal.user_id)
    async with uow.system():
        await uow.execute("delete from public.saved_reports where id = :id", {"id": report_id})


@router.post("/{report_id}/send", response_model=SavedReportOut, summary="Email the report to me now")
async def send_now(report_id: UUID, principal: CurrentPrincipal, uow: Uow) -> SavedReportOut:
    r = await _mine(uow, report_id, principal.user_id)
    await _send(uow, r, datetime.now(UTC).date())
    return _out(await _mine(uow, report_id, principal.user_id))


async def _send(uow: UnitOfWork, r: Any, today: date) -> None:
    """Run as the current principal (the owner) and queue the email; records success or the error."""
    date_from, date_to = period(r.date_range, today)
    try:
        rows = await run(uow, r.report, dict(r.params), date_from, date_to)
    except AppError as exc:
        async with uow.system():
            await uow.execute("update public.saved_reports set last_error = :e where id = :id",
                              {"e": exc.detail[:500], "id": r.id})
        raise
    async with uow.system():
        owner = (await uow.execute("select email::text as email, tenant_id from public.user_profiles where id = :u",
                                   {"u": r.owner_user_id})).one()
        await queue_email(uow, tenant_id=owner.tenant_id, template="scheduled_report", recipient=owner.email, payload={
            "name": r.name, "period": f"{date_from} to {date_to}", "table": as_text(r.report, rows),
            "link": f"{get_settings().console_url}{PAGES[r.report]}"},
            dedupe_key=f"saved-report:{r.id}:{datetime.now(UTC):%Y%m%dT%H%M%S%f}")
        await uow.execute("update public.saved_reports set last_sent_at = now(), last_error = null where id = :id",
                          {"id": r.id})


async def _owner_principal(uow: UnitOfWork, user_id: UUID) -> Principal | None:
    async with uow.system():
        u = (await uow.execute(
            "select id, email::text as email, tenant_id, actor_type::text as actor_type, partner_id, status::text "
            "as status from public.user_profiles where id = :u", {"u": user_id})).first()
    if u is None or u.status != "active":
        return None
    # The owner set the schedule from an MFA-verified session; the job acts with their current roles.
    claims = {"sub": str(u.id), "role": "authenticated", "aal": "aal2", "email": u.email}
    return Principal(user_id=u.id, email=u.email, tenant_id=u.tenant_id, actor_type=u.actor_type,
                     partner_id=u.partner_id, aal="aal2", claims=claims)


@job("reports.scheduled")
async def scheduled_reports(today: str | None = None) -> int:
    """Daily: email the weekly (Mondays) and monthly (1st) saved reports that have not gone out today."""
    day = date.fromisoformat(today) if today else datetime.now(UTC).date()
    db = runtime().db
    async with db.unit_of_work(None) as uow:
        async with uow.system():
            rows = (await uow.execute(
                """select * from public.saved_reports where schedule <> 'none'
                     and last_scheduled_for is distinct from :d""", {"d": day})).all()
    sent = 0
    for r in rows:
        if not due(r.schedule, day):
            continue
        async with db.unit_of_work(None) as lookup:
            principal = await _owner_principal(lookup, r.owner_user_id)
        if principal is None:
            continue
        try:
            async with db.unit_of_work(principal) as uow:
                await _send(uow, r, day)
                async with uow.system():
                    await uow.execute("update public.saved_reports set last_scheduled_for = :d where id = :id",
                                      {"d": day, "id": r.id})
            sent += 1
        except AppError as exc:
            async with db.unit_of_work(None) as uow, uow.system():
                await uow.execute("update public.saved_reports set last_error = :e where id = :id",
                                  {"e": exc.detail[:500], "id": r.id})
            log.warning("scheduled_report_failed", report_id=str(r.id), error=exc.detail)
    log.info("scheduled_reports", sent=sent)
    return sent
