"""Finance & reporting API (blueprint P6): invoices, statements, ageing, refunds, chargebacks, reports, CSV."""

from datetime import UTC, date, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel

from app.core.auth import CurrentPrincipal
from app.core.csvout import Format, csv_response
from app.core.db import Uow
from app.core.errors import Forbidden, Unprocessable
from app.core.permissions import require_permission
from app.modules.agency.access import Agent, holds_anywhere_in_partner, load_agent
from app.modules.finance import invoicing, payments, reports
from app.modules.finance.schemas import (
    AccountStatement,
    AgeingRow,
    BillingRunIn,
    BillingRunOut,
    CreditNoteIn,
    DisputeIn,
    DisputeOut,
    DisputeResolve,
    InvoiceDetail,
    InvoiceLineOut,
    InvoiceStatus,
    InvoiceSummary,
    PartnerSalesGroup,
    PartnerSalesRow,
    RefundOut,
    SalesGroup,
    SalesRow,
    StatementEntry,
    SupplierRow,
)

admin_router = APIRouter(prefix="/v1/admin/finance", tags=["finance"])
partner_router = APIRouter(prefix="/v1/partner", tags=["partner-finance"])
Channel = Literal["b2c", "b2b", "white_label", "api"]


def _period(date_from: date | None, date_to: date | None, *, default_days: int | None = None) -> tuple[date, date]:
    """Defaults to month to date. At most a year."""
    date_to = date_to or datetime.now(UTC).date()
    date_from = date_from or (date_to - timedelta(days=default_days) if default_days else date_to.replace(day=1))
    if date_from > date_to or date_to - date_from > timedelta(days=366):
        raise Unprocessable("Choose a range of up to one year", extra={"code": "bad_range"})
    return date_from, date_to


def _out(rows: list, fmt: Format, name: str, model: type[BaseModel]) -> list | Response:  # type: ignore[type-arg]
    return csv_response(rows, name, model) if fmt == "csv" else rows


# ====================================================================== staff ==
@admin_router.get("/invoices", response_model=list[InvoiceSummary], summary="Invoices for every partner")
async def list_invoices(principal: CurrentPrincipal, uow: Uow, partner_id: UUID | None = None,
                        status: InvoiceStatus | None = None, date_from: date | None = Query(None, alias="from"),
                        date_to: date | None = Query(None, alias="to"), format: Format = "json"):
    await require_permission(uow, "invoices.read")
    rows = await invoicing.all_invoices(uow, partner_id=partner_id, status=status, date_from=date_from,
                                        date_to=date_to)
    return _out(rows, format, "invoices.csv", InvoiceSummary)


@admin_router.post("/invoices/run", status_code=201, response_model=BillingRunOut,
                   summary="Bill credit activity up to a date (the monthly run does this on the 1st)")
async def run_billing(body: BillingRunIn, principal: CurrentPrincipal, uow: Uow) -> BillingRunOut:
    await require_permission(uow, "invoices.manage")
    ids = await invoicing.billing_run(uow, body.period_to, body.partner_id, principal.user_id)
    issued = await invoicing.all_invoices(uow, partner_id=body.partner_id, status=None, date_from=None, date_to=None)
    return BillingRunOut(period_to=body.period_to, invoices=[i for i in issued if i.id in set(ids)])


@admin_router.get("/invoices/{invoice_id}", response_model=InvoiceDetail, summary="An invoice with its lines")
async def get_invoice(invoice_id: UUID, principal: CurrentPrincipal, uow: Uow, format: Format = "json"):
    await require_permission(uow, "invoices.read")
    inv = await invoicing.invoice_detail(uow, invoice_id, partner_id=None)
    return csv_response(inv.lines, f"{inv.invoice_number}.csv", InvoiceLineOut) if format == "csv" else inv


@admin_router.post("/invoices/{invoice_id}/credit-notes", status_code=201, response_model=InvoiceDetail,
                   summary="Credit part of an invoice, or void it (no amount: credit everything outstanding)")
async def credit_invoice(invoice_id: UUID, body: CreditNoteIn, principal: CurrentPrincipal, uow: Uow) -> InvoiceDetail:
    await require_permission(uow, "invoices.manage")
    return await invoicing.issue_credit_note(uow, invoice_id, body)


@admin_router.get("/invoices/{invoice_id}/pdf", response_class=Response, summary="The invoice as a PDF",
                  responses={200: {"content": {"application/pdf": {}}}})
async def invoice_pdf(invoice_id: UUID, principal: CurrentPrincipal, uow: Uow) -> Response:
    await require_permission(uow, "invoices.read")
    return await _pdf(uow, await invoicing.invoice_detail(uow, invoice_id, partner_id=None))


async def _pdf(uow: Uow, inv: InvoiceDetail) -> Response:
    async with uow.system():
        issuer = (await uow.execute(
            "select coalesce(t.name, 'Flyzenia') from public.invoices i join public.tenants t on t.id = i.tenant_id "
            "where i.id = :id", {"id": inv.id})).scalar_one()
    return Response(invoicing.invoice_pdf(inv, issuer), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{inv.invoice_number}.pdf"'})


@admin_router.get("/ageing", response_model=list[AgeingRow], summary="Outstanding invoices by age, per partner")
async def ageing(principal: CurrentPrincipal, uow: Uow, format: Format = "json"):
    await require_permission(uow, "invoices.read")
    return _out(await invoicing.ageing_report(uow), format, "ageing.csv", AgeingRow)


@admin_router.get("/partners/{partner_id}/statement", response_model=AccountStatement,
                  summary="A partner's statement of account")
async def partner_statement_admin(partner_id: UUID, principal: CurrentPrincipal, uow: Uow,
                                  date_from: date | None = Query(None, alias="from"),
                                  date_to: date | None = Query(None, alias="to"),
                                  format: Format = "json"):
    await require_permission(uow, "invoices.read")
    s = await invoicing.statement(uow, partner_id, *_period(date_from, date_to, default_days=90))
    return csv_response(s.entries, "statement.csv", StatementEntry) if format == "csv" else s


@admin_router.get("/refunds", response_model=list[RefundOut], summary="Refunds to customers and partners")
async def list_refunds(principal: CurrentPrincipal, uow: Uow,
                       status: Literal["pending", "succeeded", "failed"] | None = None,
                       method: Literal["card", "wallet", "credit"] | None = None,
                       date_from: date | None = Query(None, alias="from"),
                       date_to: date | None = Query(None, alias="to"), limit: int = Query(500, ge=1, le=5000),
                       format: Format = "json"):
    await require_permission(uow, "payments.read")
    rows = await payments.refunds(uow, status=status, method=method, date_from=date_from, date_to=date_to,
                                  limit=limit)
    return _out(rows, format, "refunds.csv", RefundOut)


@admin_router.get("/disputes", response_model=list[DisputeOut], summary="Chargebacks")
async def list_disputes(principal: CurrentPrincipal, uow: Uow,
                        status: Literal["open", "won", "lost"] | None = None, format: Format = "json"):
    await require_permission(uow, "payments.read")
    return _out(await payments.disputes(uow, status), format, "chargebacks.csv", DisputeOut)


@admin_router.post("/disputes", status_code=201, response_model=DisputeOut,
                   summary="Record a chargeback the payment provider notified")
async def open_dispute(body: DisputeIn, principal: CurrentPrincipal, uow: Uow) -> DisputeOut:
    await require_permission(uow, "refunds.issue")
    return await payments.open_dispute(uow, body)


@admin_router.post("/disputes/{dispute_id}/resolve", response_model=DisputeOut,
                   summary="Close a chargeback: won (money kept) or lost (posted as a loss)")
async def resolve_dispute(dispute_id: UUID, body: DisputeResolve, principal: CurrentPrincipal,
                          uow: Uow) -> DisputeOut:
    await require_permission(uow, "refunds.issue")
    return await payments.resolve_dispute(uow, dispute_id, body)


@admin_router.post("/disputes/{dispute_id}/recover", response_model=DisputeOut,
                   summary="Charge a lost chargeback to the selling partner's wallet")
async def recover_dispute(dispute_id: UUID, principal: CurrentPrincipal, uow: Uow) -> DisputeOut:
    await require_permission(uow, "refunds.issue")
    await require_permission(uow, "wallet.manage")
    return await payments.recover_from_partner(uow, dispute_id)


@admin_router.get("/reports/sales", response_model=list[SalesRow],
                  summary="Sales by channel, partner, supplier or date")
async def sales_report(principal: CurrentPrincipal, uow: Uow, group_by: SalesGroup = "channel",
                       channel: Channel | None = None, date_from: date | None = Query(None, alias="from"),
                       date_to: date | None = Query(None, alias="to"), format: Format = "json",
                       tenant_id: UUID | None = Query(None, description="One storefront brand only")):
    await require_permission(uow, "reports.read")
    rows = await reports.sales(uow, group_by, *_period(date_from, date_to), channel=channel, tenant_id=tenant_id)
    return _out(rows, format, f"sales-by-{group_by}.csv", SalesRow)


@admin_router.get("/reports/suppliers", response_model=list[SupplierRow], summary="Supplier performance and cost")
async def supplier_report(principal: CurrentPrincipal, uow: Uow, date_from: date | None = Query(None, alias="from"),
                          date_to: date | None = Query(None, alias="to"), format: Format = "json"):
    await require_permission(uow, "reports.read")
    return _out(await reports.suppliers(uow, *_period(date_from, date_to)), format, "suppliers.csv", SupplierRow)


# =================================================================== partner ==
async def _invoice_reader(uow: Uow) -> Agent:
    agent = await load_agent(uow)
    if not await holds_anywhere_in_partner(uow, agent, "invoices.read"):
        raise Forbidden("Missing permission 'invoices.read'")
    return agent


@partner_router.get("/invoices", response_model=list[InvoiceSummary], summary="My company's invoices")
async def my_invoices(principal: CurrentPrincipal, uow: Uow, format: Format = "json"):
    agent = await _invoice_reader(uow)
    return _out(await invoicing.partner_invoices(uow, agent.partner_id), format, "invoices.csv", InvoiceSummary)


@partner_router.get("/invoices/{invoice_id}", response_model=InvoiceDetail, summary="An invoice with its lines")
async def my_invoice(invoice_id: UUID, principal: CurrentPrincipal, uow: Uow, format: Format = "json"):
    agent = await _invoice_reader(uow)
    inv = await invoicing.invoice_detail(uow, invoice_id, partner_id=agent.partner_id)
    return csv_response(inv.lines, f"{inv.invoice_number}.csv", InvoiceLineOut) if format == "csv" else inv


@partner_router.get("/invoices/{invoice_id}/pdf", response_class=Response, summary="My invoice as a PDF",
                    responses={200: {"content": {"application/pdf": {}}}})
async def my_invoice_pdf(invoice_id: UUID, principal: CurrentPrincipal, uow: Uow) -> Response:
    agent = await _invoice_reader(uow)
    return await _pdf(uow, await invoicing.invoice_detail(uow, invoice_id, partner_id=agent.partner_id))


@partner_router.get("/statement", response_model=AccountStatement, summary="My statement of account and ageing")
async def my_statement(principal: CurrentPrincipal, uow: Uow, date_from: date | None = Query(None, alias="from"),
                       date_to: date | None = Query(None, alias="to"), format: Format = "json"):
    agent = await _invoice_reader(uow)
    s = await invoicing.statement(uow, agent.partner_id, *_period(date_from, date_to, default_days=90))
    return csv_response(s.entries, "statement.csv", StatementEntry) if format == "csv" else s


@partner_router.get("/reports/sales", response_model=list[PartnerSalesRow],
                    summary="My sales by agent, branch, customer or date (within my reporting scope)")
async def my_sales(principal: CurrentPrincipal, uow: Uow, group_by: PartnerSalesGroup = "agent",
                   date_from: date | None = Query(None, alias="from"), date_to: date | None = Query(None, alias="to"),
                   format: Format = "json"):
    agent = await load_agent(uow)
    rows = await reports.partner_sales(uow, agent, group_by, *_period(date_from, date_to))
    return _out(rows, format, f"my-sales-by-{group_by}.csv", PartnerSalesRow)
