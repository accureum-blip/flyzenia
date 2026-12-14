"""Celery workers: ticketing, supplier polling, notifications, reconciliation, maintenance.

Run locally:
    uv run celery -A app.workers.celery_app worker -l info
    uv run celery -A app.workers.celery_app beat -l info
"""

from typing import Any

from celery import Celery, signals
from celery.schedules import crontab

from app.core.config import get_settings
from app.core.context import RequestInfo, get_request_info, set_request_info
from app.core.logging import configure_logging

settings = get_settings()
configure_logging(settings.log_level, settings.log_json)

celery_app = Celery("flyzenia", broker=settings.redis_url, backend=settings.redis_url,
                    include=["app.workers.tasks"])
celery_app.conf.update(
    task_acks_late=True,                 # re-deliver if a worker dies mid-task
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_serializer="json",
    accept_content=["json"],
    result_expires=3600,
    timezone="UTC",
    beat_schedule={
        "purge-expired-idempotency-keys": {"task": "maintenance.purge_idempotency_keys", "schedule": 3600.0},
        "expire-unpaid-bookings": {"task": "bookings.expire_unpaid", "schedule": 60.0},
        "expire-corporate-approvals": {"task": "corporate.expire_approvals", "schedule": 60.0},
        "corporate-approval-reminders": {"task": "corporate.approval_reminders", "schedule": 900.0},
        "recover-stuck-bookings": {"task": "bookings.recover", "schedule": 120.0},
        "sweep-notifications": {"task": "notifications.sweep", "schedule": 120.0},
        "reconcile-ledger": {"task": "finance.reconcile", "schedule": 3600.0},
        "verify-domains": {"task": "tenants.verify_domains", "schedule": 300.0},
        "check-certificates": {"task": "tenants.check_certificates", "schedule": 3600.0},
        "deliver-webhooks": {"task": "webhooks.deliver", "schedule": 30.0},
        "flush-api-usage": {"task": "apidist.flush_usage", "schedule": 60.0},
        "score-providers": {"task": "providers.score", "schedule": 300.0},
        "marketing-costs": {"task": "marketing.post_costs", "schedule": crontab(minute=15, hour=2)},
        # ECB reference rates are published ~16:00 CET on working days; 15:30 and 17:30 UTC catch them
        # (the second run is a no-op unless the first missed). Weekends simply find nothing new.
        "fx-rates": {"task": "fx.refresh", "schedule": crontab(minute=30, hour="15,17", day_of_week="1-5")},
        # 1st of the month, 02:00 UTC: invoice last month's credit activity.
        # Daily 08:00 UTC: overdue invoice reminders (1, 7, 14, 30, 60 days).
        "overdue-reminders": {"task": "finance.overdue_reminders", "schedule": crontab(minute=0, hour=8)},
        # Daily 08:10 UTC: cruise balances due within a week.
        "balance-reminders": {"task": "bookings.balance_reminders", "schedule": crontab(minute=10, hour=8)},
        "scheduled-reports": {"task": "reports.scheduled", "schedule": crontab(minute=0, hour=7)},
        "monthly-invoices": {"task": "finance.monthly_invoices", "schedule": crontab(minute=0, hour=2, day_of_month=1)},
        # Daily 06:30 UTC: reminders and suspension for overdue brand and API bills.
        "tenant-bill-dunning": {"task": "tenants.bill_dunning", "schedule": crontab(minute=30, hour=6)},
        "api-bill-dunning": {"task": "apidist.bill_dunning", "schedule": crontab(minute=40, hour=6)},
        # 1st of the month, 03:00 UTC: white-label subscription bills for last month.
        "monthly-tenant-bills": {"task": "tenants.monthly_bills",
                                 "schedule": crontab(minute=0, hour=3, day_of_month=1)},
        # 1st of the month, 04:00 UTC: API usage bills for last month (after usage is flushed).
        "monthly-api-bills": {"task": "apidist.monthly_bills", "schedule": crontab(minute=0, hour=4, day_of_month=1)},
    },
)


# Propagate the HTTP correlation id into tasks so logs/audit can be traced end to end.
@signals.before_task_publish.connect
def _add_correlation_header(headers: dict[str, Any] | None = None, **_: Any) -> None:
    cid = get_request_info().correlation_id
    if headers is not None and cid:
        headers.setdefault("correlation_id", cid)


@signals.task_prerun.connect
def _restore_correlation(task: Any = None, **_: Any) -> None:
    cid = getattr(task.request, "correlation_id", None) if task else None
    set_request_info(RequestInfo(correlation_id=cid or (task.request.id if task else None)))
