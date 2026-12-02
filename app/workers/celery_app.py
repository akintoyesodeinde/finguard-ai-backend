"""Celery worker configuration with all 8 named queues, DLX, bounded retries & time limits."""

from __future__ import annotations

from celery import Celery
from kombu import Exchange, Queue

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "finguard_ai",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=["app.workers.tasks"],
)

default_exchange = Exchange("finguard.events", type="direct", durable=True)
dlx_exchange = Exchange("finguard.dlx", type="direct", durable=True)

DLX_ARGS = {
    "x-dead-letter-exchange": "finguard.dlx",
    "x-dead-letter-routing-key": "dead-letter",
}

MANDATORY_QUEUES = (
    "fraud.scoring",
    "fraud.alerts",
    "fraud.notifications",
    "ml.training",
    "ml.monitoring",
    "reports.generation",
    "integrations.webhooks",
    "dead-letter",
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=120,
    task_time_limit=180,
    task_always_eager=settings.CELERY_TASK_ALWAYS_EAGER,
    broker_connection_retry_on_startup=True,
    task_default_exchange="finguard.events",
    task_default_queue="fraud.scoring",
    task_queues=[
        Queue("fraud.scoring", default_exchange, routing_key="fraud.scoring", queue_arguments=DLX_ARGS),
        Queue("fraud.alerts", default_exchange, routing_key="fraud.alerts", queue_arguments=DLX_ARGS),
        Queue("fraud.notifications", default_exchange, routing_key="fraud.notifications", queue_arguments=DLX_ARGS),
        Queue("ml.training", default_exchange, routing_key="ml.training", queue_arguments=DLX_ARGS),
        Queue("ml.monitoring", default_exchange, routing_key="ml.monitoring", queue_arguments=DLX_ARGS),
        Queue("reports.generation", default_exchange, routing_key="reports.generation", queue_arguments=DLX_ARGS),
        Queue("integrations.webhooks", default_exchange, routing_key="integrations.webhooks", queue_arguments=DLX_ARGS),
        Queue("dead-letter", dlx_exchange, routing_key="dead-letter"),
    ],
)
