"""Transactional outbox writer and database-backed idempotent event consumer deduplicator."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.telemetry import get_correlation_id
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.messaging.events import EVENT_ROUTING_MAP, DomainEventType
from app.infrastructure.messaging.models import OutboxEventModel, ProcessedEventModel


async def enqueue_outbox_event(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID | None,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    event_type: DomainEventType,
    payload: dict[str, Any],
    event_version: str = "1.0",
) -> OutboxEventModel:
    """Persist an outbox event atomically within the caller's open MySQL transaction."""
    event_id = generate_uuid7()
    occurred_at = datetime.now(UTC).replace(tzinfo=None).isoformat() + "Z"
    envelope = {
        "event_id": str(event_id),
        "event_type": event_type.value,
        "event_version": event_version,
        "organization_id": str(organization_id) if organization_id else None,
        "aggregate_type": aggregate_type,
        "aggregate_id": str(aggregate_id),
        "occurred_at": occurred_at,
        "correlation_id": get_correlation_id(),
        "data": payload,
    }
    row = OutboxEventModel(
        id=event_id,
        organization_id=organization_id,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        event_type=event_type.value,
        event_version=event_version,
        routing_key=EVENT_ROUTING_MAP[event_type],
        payload_json=envelope,
        correlation_id=get_correlation_id() or None,
    )
    session.add(row)
    return row


async def claim_event_for_consumer(
    session: AsyncSession,
    *,
    consumer_name: str,
    event_id: uuid.UUID,
    organization_id: uuid.UUID | None = None,
) -> bool:
    """Idempotent consumer claim backed by UNIQUE(consumer_name, event_id).

    Returns True if newly claimed, False if already processed (duplicate delivery).
    """
    try:
        async with session.begin_nested():
            session.add(
                ProcessedEventModel(
                    id=generate_uuid7(),
                    consumer_name=consumer_name,
                    event_id=event_id,
                    organization_id=organization_id,
                )
            )
            await session.flush()
        return True
    except IntegrityError:
        return False
