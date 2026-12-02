"""SQLAlchemy 2.x models for payment providers, tenant integrations, provider events & webhooks."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.persistence.types import BinaryUUID


class PaymentProviderModel(Base):
    __tablename__ = "payment_providers"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    provider_code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    environment: Mapped[str] = mapped_column(String(32), nullable=False, default="SANDBOX_TEST")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )


class OrganizationIntegrationModel(Base):
    __tablename__ = "organization_integrations"
    __table_args__ = (
        CheckConstraint("environment = 'SANDBOX_TEST'", name="ck_org_integrations_sandbox_only"),
    )

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    provider_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("payment_providers.id", ondelete="RESTRICT"), nullable=False
    )
    provider_code: Mapped[str] = mapped_column(String(64), nullable=False)
    environment: Mapped[str] = mapped_column(String(32), nullable=False, default="SANDBOX_TEST")
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    webhook_secret_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    api_key_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False),
        nullable=False,
        server_default=func.utc_timestamp(),
        onupdate=func.utc_timestamp(),
    )


class ProviderEventModel(Base):
    __tablename__ = "provider_events"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "provider_code",
            "provider_event_id",
            name="uq_provider_events_org_provider_event",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    integration_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("organization_integrations.id", ondelete="SET NULL"), nullable=True
    )
    provider_code: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="RECEIVED")
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)


class WebhookDeliveryModel(Base):
    __tablename__ = "webhook_deliveries"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    provider_event_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("provider_events.id", ondelete="SET NULL"), nullable=True
    )
    integration_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("organization_integrations.id", ondelete="SET NULL"), nullable=True
    )
    external_event_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    signature_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    http_status: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )
