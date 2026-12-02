"""SQLAlchemy 2.x models for configurable fraud detection rules and evaluations."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.persistence.types import BinaryUUID


class FraudRuleModel(Base):
    __tablename__ = "fraud_rules"
    __table_args__ = (UniqueConstraint("organization_id", "code", name="uq_fraud_rules_org_code"),)

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="BEHAVIORAL")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="DRAFT")
    active_version_id: Mapped[uuid.UUID | None] = mapped_column(BinaryUUID(), nullable=True)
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


class FraudRuleVersionModel(Base):
    __tablename__ = "fraud_rule_versions"
    __table_args__ = (UniqueConstraint("rule_id", "version", name="uq_fraud_rule_version"),)

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    rule_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("fraud_rules.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    conditions_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    weight: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("10.00"))
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    is_mandatory_override: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    override_recommendation: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="DRAFT")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )


class RuleEvaluationModel(Base):
    __tablename__ = "rule_evaluations"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False
    )
    assessment_id: Mapped[uuid.UUID | None] = mapped_column(BinaryUUID(), nullable=True)
    rule_version_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("fraud_rule_versions.id", ondelete="RESTRICT"), nullable=False
    )
    matched: Mapped[bool] = mapped_column(Boolean, nullable=False)
    contribution: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    evaluation_details_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )
