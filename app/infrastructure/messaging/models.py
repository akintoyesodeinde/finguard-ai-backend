"""SQLAlchemy 2.x models for transactional outbox and consumer event deduplication."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.persistence.types import BinaryUUID


class OutboxEventModel(Base):
    __tablename__ = "outbox_events"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True
    )
    aggregate_type: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), nullable=False)
    event_type: Mapped[str] = mapped_column(String(96), nullable=False)
    event_version: Mapped[str] = mapped_column(String(16), nullable=False, default="1.0")
    routing_key: Mapped[str] = mapped_column(String(96), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)


class ProcessedEventModel(Base):
    __tablename__ = "processed_events"
    __table_args__ = (
        UniqueConstraint("consumer_name", "event_id", name="uq_processed_events_consumer_event"),
    )

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    consumer_name: Mapped[str] = mapped_column(String(128), nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), nullable=False)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(BinaryUUID(), nullable=True)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )
