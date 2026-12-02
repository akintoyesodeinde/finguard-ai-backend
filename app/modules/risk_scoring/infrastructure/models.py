"""SQLAlchemy 2.x models for risk policies, versioned assessments, factors, decisions & approvals."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.persistence.types import BinaryUUID


class RiskPolicyModel(Base):
    __tablename__ = "risk_policies"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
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


class RiskPolicyVersionModel(Base):
    __tablename__ = "risk_policy_versions"
    __table_args__ = (UniqueConstraint("policy_id", "version", name="uq_risk_policy_version"),)

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    policy_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("risk_policies.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    thresholds_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    weights_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    fallback_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="RULES_ONLY_REVIEW"
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="DRAFT")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )


class RiskAssessmentModel(Base):
    __tablename__ = "risk_assessments"
    __table_args__ = (
        CheckConstraint("risk_score >= 0 AND risk_score <= 100", name="ck_risk_score_range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False
    )
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("ml_model_versions.id", ondelete="SET NULL"), nullable=True
    )
    policy_version_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("risk_policy_versions.id", ondelete="SET NULL"), nullable=True
    )
    feature_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1.0.0")
    risk_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    fraud_probability: Mapped[Decimal | None] = mapped_column(Numeric(9, 8), nullable=True)
    ml_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    rules_score: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    anomaly_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    scoring_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="HYBRID")
    scoring_latency_ms: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), nullable=False, default=Decimal("0.00")
    )
    scored_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )


class RiskFactorModel(Base):
    __tablename__ = "risk_factors"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    assessment_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("risk_assessments.id", ondelete="CASCADE"), nullable=False
    )
    factor_code: Mapped[str] = mapped_column(String(64), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="RULE")
    feature_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contribution: Mapped[Decimal] = mapped_column(Numeric(8, 4), nullable=False)
    direction: Mapped[str] = mapped_column(String(16), nullable=False, default="INCREASES_RISK")
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )


class RiskDecisionModel(Base):
    __tablename__ = "risk_decisions"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    assessment_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(),
        ForeignKey("risk_assessments.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    recommendation: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    override_applied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_advisory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )


class ApprovalRequestModel(Base):
    """Maker-checker dual-control approval queue for sensitive operations (ADR-017)."""

    __tablename__ = "approval_requests"
    __table_args__ = (
        CheckConstraint(
            "approved_by IS NULL OR approved_by <> requested_by",
            name="ck_approval_maker_checker_distinct",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    requested_by: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    decision_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
