"""Console API for API distribution: staff registration, plans and bills; partner self-service for keys and webhooks.

Key and webhook-secret creation are deliberately not idempotent-replayed: a replay would have to store the secret.
"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Request, Response
from fastapi.responses import JSONResponse

from app.core.auth import CurrentPrincipal
from app.core.csvout import Format, csv_response
from app.core.db import Uow
from app.core.errors import Forbidden
from app.core.idempotency import run_idempotent
from app.core.permissions import require_permission
from app.modules.apidist import billing, clients, requests, webhooks
from app.modules.apidist.schemas import (
    AccessDecision,
    AccessRequestIn,
    AccessRequestOut,
    ApiBillOut,
    ApiBillPaid,
    ApiBillRun,
    ApiClientCreate,
    ApiClientDetail,
    ApiClientSummary,
    ApiClientUpdate,
    ApiKeyCreated,
    ApiKeyIn,
    ApiKeyOut,
    ApiPlanIn,
    ApiPlanOut,
    ApiPlanUpdate,
    ApiSubscriptionOut,
    ClientStatusChange,
    DeliveryOut,
    PlanChange,
    WebhookCreated,
    WebhookIn,
    WebhookOut,
    WebhookUpdate,
)

admin_router = APIRouter(prefix="/v1/admin", tags=["api-distribution"])
client_router = APIRouter(prefix="/v1/api-clients/{client_id}", tags=["api-distribution"])
partner_router = APIRouter(prefix="/v1/partner", tags=["api-distribution"])
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=255)]


# ==================================================================== staff ==
@admin_router.get("/api-clients", response_model=list[ApiClientSummary], summary="Every API client")
async def list_clients(principal: CurrentPrincipal, uow: Uow, partner_id: UUID | None = None) -> list[ApiClientSummary]:
    await clients.require_staff(uow)
    return await clients.list_clients(uow, partner_id)


@admin_router.post("/api-clients", status_code=201, response_model=ApiClientDetail,
                   summary="Register an API client for a partner (idempotent)")
async def create_client(body: ApiClientCreate, request: Request, principal: CurrentPrincipal, uow: Uow,
                        idempotency_key: IdempotencyKey) -> JSONResponse:
    async def handler() -> tuple[int, ApiClientDetail]:
        return 201, await clients.create_client(uow, body)

    return await run_idempotent(uow, request, scope="POST /v1/admin/api-clients", payload=body, handler=handler)


@admin_router.post("/api-clients/{client_id}/suspend", response_model=ApiClientDetail,
                   summary="Suspend: every key stops working at once")
async def suspend_client(client_id: UUID, body: ClientStatusChange, principal: CurrentPrincipal,
                         uow: Uow) -> ApiClientDetail:
    return await clients.set_status(uow, client_id, False, body.reason)


@admin_router.post("/api-clients/{client_id}/reactivate", response_model=ApiClientDetail, summary="Reactivate")
async def reactivate_client(client_id: UUID, principal: CurrentPrincipal, uow: Uow) -> ApiClientDetail:
    return await clients.set_status(uow, client_id, True, None)


@admin_router.put("/api-clients/{client_id}/subscription", response_model=ApiSubscriptionOut,
                  summary="Move the client to another plan from today")
async def change_plan(client_id: UUID, body: PlanChange, principal: CurrentPrincipal, uow: Uow) -> ApiSubscriptionOut:
    return await clients.change_plan(uow, client_id, body.plan_code)


@admin_router.get("/api-plans", response_model=list[ApiPlanOut], summary="API plans")
async def list_plans(principal: CurrentPrincipal, uow: Uow) -> list[ApiPlanOut]:
    return await clients.list_plans(uow)


@admin_router.post("/api-plans", status_code=201, response_model=ApiPlanOut, summary="Create an API plan")
async def create_plan(body: ApiPlanIn, principal: CurrentPrincipal, uow: Uow) -> ApiPlanOut:
    return await clients.create_plan(uow, body)


@admin_router.patch("/api-plans/{plan_id}", response_model=ApiPlanOut,
                    summary="Rename or retire a plan (terms are fixed once used)")
async def update_plan(plan_id: UUID, body: ApiPlanUpdate, principal: CurrentPrincipal, uow: Uow) -> ApiPlanOut:
    return await clients.update_plan(uow, plan_id, body)


@admin_router.get("/api-bills", response_model=list[ApiBillOut], summary="API usage bills")
async def list_bills(principal: CurrentPrincipal, uow: Uow, status: Literal["open", "paid", "overdue"] | None = None,
                     format: Format = "json"):
    await require_permission(uow, "invoices.read")
    rows = await billing.bills(uow, status=status)
    return csv_response(rows, "api-bills.csv", ApiBillOut) if format == "csv" else rows


@admin_router.post("/api-bills/run", response_model=list[ApiBillOut],
                   summary="Bill API clients for an ended month (already-billed clients are skipped)")
async def run_bills(body: ApiBillRun, principal: CurrentPrincipal, uow: Uow) -> list[ApiBillOut]:
    await require_permission(uow, "invoices.manage")
    ids = set(await billing.run(uow, body.month, body.api_client_id, principal.user_id))
    return [b for b in await billing.bills(uow) if b.id in ids]


@admin_router.get("/api-bills/{bill_id}/pdf", response_class=Response, summary="An API bill as a PDF",
                  responses={200: {"content": {"application/pdf": {}}}})
async def bill_pdf(bill_id: UUID, principal: CurrentPrincipal, uow: Uow) -> Response:
    await require_permission(uow, "invoices.read")
    return _bill_pdf(await billing.bill(uow, bill_id))


def _bill_pdf(b: ApiBillOut) -> Response:
    return Response(billing.bill_pdf(b), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{b.bill_number}.pdf"'})


@admin_router.post("/api-bills/{bill_id}/paid", response_model=ApiBillOut, summary="Record payment of a bill")
async def bill_paid(bill_id: UUID, body: ApiBillPaid, principal: CurrentPrincipal, uow: Uow) -> ApiBillOut:
    await require_permission(uow, "invoices.manage")
    return await billing.mark_paid(uow, bill_id, body.reference)


# ================================================================== partner ==
@partner_router.get("/api-clients", response_model=list[ApiClientSummary],
                    summary="Your company's API clients")
async def my_clients(principal: CurrentPrincipal, uow: Uow) -> list[ApiClientSummary]:
    if principal.partner_id is None:
        raise Forbidden("You are not a member of a partner account", extra={"code": "not_partner_member"})
    return await clients.list_clients(uow, principal.partner_id)


@partner_router.get("/api-plans", response_model=list[ApiPlanOut], summary="API plans you can ask for")
async def my_plans(principal: CurrentPrincipal, uow: Uow) -> list[ApiPlanOut]:
    return await requests.available_plans(uow)


@partner_router.get("/api-requests", response_model=list[AccessRequestOut], summary="Your API access requests")
async def my_requests(principal: CurrentPrincipal, uow: Uow) -> list[AccessRequestOut]:
    return await requests.mine(uow)


@partner_router.post("/api-requests", status_code=201, response_model=AccessRequestOut,
                     summary="Ask for a new API client or a plan change")
async def request_access(body: AccessRequestIn, principal: CurrentPrincipal, uow: Uow) -> AccessRequestOut:
    return await requests.create(uow, body)


@partner_router.post("/api-requests/{request_id}/withdraw", response_model=AccessRequestOut,
                     summary="Withdraw a waiting request")
async def withdraw_request(request_id: UUID, principal: CurrentPrincipal, uow: Uow) -> AccessRequestOut:
    return await requests.withdraw(uow, request_id)


@admin_router.get("/api-requests", response_model=list[AccessRequestOut], summary="Partners' API access requests")
async def access_requests(principal: CurrentPrincipal, uow: Uow,
                          status: Literal["pending", "approved", "declined", "withdrawn"] | None = None,
                          ) -> list[AccessRequestOut]:
    return await requests.staff_list(uow, status)


@admin_router.post("/api-requests/{request_id}/decision", response_model=AccessRequestOut,
                   summary="Approve (creates the client or changes the plan) or decline a request")
async def decide_request(request_id: UUID, body: AccessDecision, principal: CurrentPrincipal,
                         uow: Uow) -> AccessRequestOut:
    return await requests.decide(uow, request_id, body)


# ========================================================= one client (both) ==
@client_router.get("", response_model=ApiClientDetail, summary="Client detail: plan, keys, 31 days of usage")
async def get_client(client_id: UUID, principal: CurrentPrincipal, uow: Uow) -> ApiClientDetail:
    return await clients.detail(uow, client_id)


@client_router.patch("", response_model=ApiClientDetail, summary="Name, contact and allowed addresses")
async def update_client(client_id: UUID, body: ApiClientUpdate, principal: CurrentPrincipal,
                        uow: Uow) -> ApiClientDetail:
    return await clients.update_client(uow, client_id, body)


@client_router.get("/subscriptions", response_model=list[ApiSubscriptionOut], summary="Plan history")
async def client_subscriptions(client_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[ApiSubscriptionOut]:
    await clients.require_client(uow, client_id)
    return await clients.subscriptions(uow, client_id)


@client_router.post("/keys", status_code=201, response_model=ApiKeyCreated,
                    summary="Create a key (the full key is returned once)")
async def create_key(client_id: UUID, body: ApiKeyIn, principal: CurrentPrincipal, uow: Uow,
                     response: Response) -> ApiKeyCreated:
    response.headers["Cache-Control"] = "no-store"
    return await clients.create_key(uow, client_id, body)


@client_router.post("/keys/{key_id}/revoke", response_model=ApiKeyOut, summary="Revoke a key at once")
async def revoke_key(client_id: UUID, key_id: UUID, principal: CurrentPrincipal, uow: Uow) -> ApiKeyOut:
    return await clients.revoke_key(uow, client_id, key_id)


@client_router.get("/webhooks", response_model=list[WebhookOut], summary="Webhook endpoints")
async def list_webhooks(client_id: UUID, principal: CurrentPrincipal, uow: Uow) -> list[WebhookOut]:
    return await webhooks.list_endpoints(uow, client_id)


@client_router.post("/webhooks", status_code=201, response_model=WebhookCreated,
                    summary="Add an endpoint (the signing secret is returned once)")
async def create_webhook(client_id: UUID, body: WebhookIn, principal: CurrentPrincipal, uow: Uow,
                         response: Response) -> WebhookCreated:
    response.headers["Cache-Control"] = "no-store"
    return await webhooks.create_endpoint(uow, client_id, body)


@client_router.patch("/webhooks/{endpoint_id}", response_model=WebhookOut, summary="Change or disable an endpoint")
async def update_webhook(client_id: UUID, endpoint_id: UUID, body: WebhookUpdate, principal: CurrentPrincipal,
                         uow: Uow) -> WebhookOut:
    return await webhooks.update_endpoint(uow, client_id, endpoint_id, body)


@client_router.delete("/webhooks/{endpoint_id}", status_code=204, summary="Delete an endpoint and its deliveries")
async def delete_webhook(client_id: UUID, endpoint_id: UUID, principal: CurrentPrincipal, uow: Uow) -> Response:
    await webhooks.delete_endpoint(uow, client_id, endpoint_id)
    return Response(status_code=204)


@client_router.post("/webhooks/{endpoint_id}/rotate-secret", response_model=WebhookCreated,
                    summary="Replace the signing secret (returned once)")
async def rotate_webhook_secret(client_id: UUID, endpoint_id: UUID, principal: CurrentPrincipal, uow: Uow,
                                response: Response) -> WebhookCreated:
    response.headers["Cache-Control"] = "no-store"
    return await webhooks.rotate_secret(uow, client_id, endpoint_id)


@client_router.post("/webhooks/{endpoint_id}/test", response_model=DeliveryOut, summary="Send a ping event")
async def test_webhook(client_id: UUID, endpoint_id: UUID, principal: CurrentPrincipal, uow: Uow) -> DeliveryOut:
    return await webhooks.send_test(uow, client_id, endpoint_id)


@client_router.get("/deliveries", response_model=list[DeliveryOut], summary="Recent webhook deliveries")
async def list_deliveries(client_id: UUID, principal: CurrentPrincipal, uow: Uow,
                          status: Literal["pending", "delivered", "failed"] | None = None) -> list[DeliveryOut]:
    return await webhooks.deliveries(uow, client_id, status=status)


@client_router.post("/deliveries/{delivery_id}/retry", response_model=DeliveryOut, summary="Deliver again")
async def retry_delivery(client_id: UUID, delivery_id: UUID, principal: CurrentPrincipal, uow: Uow) -> DeliveryOut:
    return await webhooks.redeliver(uow, client_id, delivery_id)


@client_router.get("/bills", response_model=list[ApiBillOut], summary="The client's API bills")
async def client_bills(client_id: UUID, principal: CurrentPrincipal, uow: Uow, format: Format = "json"):
    await clients.require_client(uow, client_id)
    rows = await billing.bills(uow, client_id=client_id)
    return csv_response(rows, "api-bills.csv", ApiBillOut) if format == "csv" else rows


@client_router.get("/bills/{bill_id}/pdf", response_class=Response, summary="An API bill as a PDF",
                   responses={200: {"content": {"application/pdf": {}}}})
async def client_bill_pdf(client_id: UUID, bill_id: UUID, principal: CurrentPrincipal, uow: Uow) -> Response:
    await clients.require_client(uow, client_id)
    return _bill_pdf(await billing.bill(uow, bill_id, client_id))
