"""Transactional Outbox Publisher polling MySQL and dispatching to RabbitMQ/Celery queues."""

from __future__ import annotations

import asyncio
import signal
from datetime import UTC, datetime

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.database import dispose_engine, get_session_factory
from app.core.telemetry import OUTBOX_UNPUBLISHED_EVENTS, configure_logging, get_logger
from app.infrastructure.messaging.models import OutboxEventModel
from app.workers.celery_app import celery_app
from app.workers.tasks import _handle_domain_event_async

logger = get_logger(__name__)
_STOP = False


async def publish_outbox_batch(batch_size: int = 50) -> int:
    """Claim unpublished outbox rows with SKIP LOCKED and dispatch via RabbitMQ or direct RDS mode."""
    settings = get_settings()
    factory = get_session_factory()
    published_count = 0
    async with factory() as session:
        backlog = (
            await session.execute(
                select(func.count(OutboxEventModel.id)).where(
                    OutboxEventModel.published_at.is_(None),
                    OutboxEventModel.attempts < settings.OUTBOX_MAX_ATTEMPTS,
                )
            )
        ).scalar_one()
        OUTBOX_UNPUBLISHED_EVENTS.set(int(backlog))

        stmt = (
            select(OutboxEventModel)
            .where(
                OutboxEventModel.published_at.is_(None),
                OutboxEventModel.attempts < settings.OUTBOX_MAX_ATTEMPTS,
            )
            .order_by(OutboxEventModel.created_at.asc())
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
        rows = list((await session.execute(stmt)).scalars().all())
        for row in rows:
            consumer_name = f"consumer:{row.routing_key}"
            try:
                if settings.LIGHTWEIGHT_OUTBOX_DIRECT_MODE:
                    # 1 GiB EC2 micro profile: durable RDS-backed async processing without RabbitMQ.
                    # Preserves at-least-once outbox delivery + idempotent processed_events guard.
                    await _handle_domain_event_async(consumer_name, row.payload_json)
                else:
                    celery_app.send_task(
                        "finguard.process_domain_event",
                        kwargs={
                            "envelope": row.payload_json,
                            "consumer_name": consumer_name,
                        },
                        queue=row.routing_key,
                        routing_key=row.routing_key,
                    )
                row.published_at = datetime.now(UTC).replace(tzinfo=None)
                row.attempts += 1
                row.last_error = None
                published_count += 1
            except Exception as exc:
                row.attempts += 1
                row.last_error = str(exc)[:1000]
                logger.warning(
                    "outbox_publish_failed",
                    event_id=str(row.id),
                    routing_key=row.routing_key,
                    direct_mode=settings.LIGHTWEIGHT_OUTBOX_DIRECT_MODE,
                    attempts=row.attempts,
                    error=str(exc),
                )
        await session.commit()
    return published_count


async def run_publisher_loop(poll_interval_seconds: float = 2.0) -> None:
    configure_logging()
    logger.info("outbox_publisher_started")
    try:
        while not _STOP:
            try:
                count = await publish_outbox_batch()
                if count > 0:
                    logger.info("outbox_batch_published", count=count)
            except Exception as exc:
                logger.error("outbox_poll_error", error=str(exc))
            await asyncio.sleep(poll_interval_seconds)
    finally:
        await dispose_engine()
        logger.info("outbox_publisher_stopped")


def _handle_signal(_sig: int, _frame: object) -> None:
    global _STOP
    _STOP = True


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    asyncio.run(run_publisher_loop())
