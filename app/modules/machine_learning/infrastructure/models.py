"""SQLAlchemy 2.x models for ML datasets, training runs, registry, predictions, and drift."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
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


class MLDatasetModel(Base):
    __tablename__ = "ml_datasets"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False, default="SYNTHETIC")
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fraud_rate: Mapped[Decimal] = mapped_column(
        Numeric(7, 6), nullable=False, default=Decimal("0.010000")
    )
    seed: Mapped[int] = mapped_column(Integer, nullable=False, default=42)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1.0.0")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )


class MLTrainingRunModel(Base):
    __tablename__ = "ml_training_runs"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True
    )
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("ml_datasets.id", ondelete="RESTRICT"), nullable=False
    )
    algorithm: Mapped[str] = mapped_column(String(64), nullable=False)
    mlflow_run_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    hyperparameters_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="QUEUED")
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )


class MLModelModel(Base):
    __tablename__ = "ml_models"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    model_type: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False),
        nullable=False,
        server_default=func.utc_timestamp(),
        onupdate=func.utc_timestamp(),
    )


class MLModelVersionModel(Base):
    __tablename__ = "ml_model_versions"
    __table_args__ = (UniqueConstraint("model_id", "version", name="uq_ml_model_version"),)

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True
    )
    model_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("ml_models.id", ondelete="CASCADE"), nullable=False
    )
    training_run_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("ml_training_runs.id", ondelete="SET NULL"), nullable=True
    )
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_uri: Mapped[str] = mapped_column(String(512), nullable=False)
    artifact_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1.0.0")
    mlflow_model_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="CANDIDATE")
    proposed_by: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )


class MLModelMetricModel(Base):
    __tablename__ = "ml_model_metrics"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("ml_model_versions.id", ondelete="CASCADE"), nullable=False
    )
    dataset_split: Mapped[str] = mapped_column(String(32), nullable=False, default="test")
    metric_name: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_value: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )


class MLPredictionModel(Base):
    __tablename__ = "ml_predictions"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False
    )
    assessment_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("risk_assessments.id", ondelete="SET NULL"), nullable=True
    )
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("ml_model_versions.id", ondelete="RESTRICT"), nullable=False
    )
    probability: Mapped[Decimal] = mapped_column(Numeric(9, 8), nullable=False)
    anomaly_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    inference_latency_ms: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), nullable=False, default=Decimal("0.00")
    )
    shap_values_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    predicted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )


class MLModelDeploymentModel(Base):
    __tablename__ = "ml_model_deployments"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True
    )
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("ml_model_versions.id", ondelete="CASCADE"), nullable=False
    )
    environment: Mapped[str] = mapped_column(String(32), nullable=False, default="SANDBOX")
    deployment_status: Mapped[str] = mapped_column(String(32), nullable=False, default="SHADOW")
    deployed_by: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    deployed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )
    rolled_back_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)


class MLDriftReportModel(Base):
    __tablename__ = "ml_drift_reports"

    id: Mapped[uuid.UUID] = mapped_column(BinaryUUID(), primary_key=True, default=generate_uuid7)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        BinaryUUID(), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True
    )
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        BinaryUUID(), ForeignKey("ml_model_versions.id", ondelete="CASCADE"), nullable=False
    )
    drift_score: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    psi_score: Mapped[Decimal] = mapped_column(
        Numeric(8, 6), nullable=False, default=Decimal("0.000000")
    )
    ks_statistic: Mapped[Decimal] = mapped_column(
        Numeric(8, 6), nullable=False, default=Decimal("0.000000")
    )
    missing_feature_ratio: Mapped[Decimal] = mapped_column(
        Numeric(7, 6), nullable=False, default=Decimal("0.000000")
    )
    prediction_mean: Mapped[Decimal] = mapped_column(
        Numeric(9, 8), nullable=False, default=Decimal("0.00000000")
    )
    alert_triggered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    feature_drift_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    report_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.utc_timestamp()
    )
