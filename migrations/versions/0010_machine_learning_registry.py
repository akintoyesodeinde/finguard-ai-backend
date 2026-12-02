"""0010 Machine learning registry.

Revision ID: 0010_machine_learning_registry
Revises: 0009_risk_policies_assessments
Create Date: 2026-11-24 05:39:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MYSQL_OPTS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}


def upgrade() -> None:
    op.create_table(
        "ml_datasets",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("source_type", sa.String(64), nullable=False, server_default="SYNTHETIC"),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("object_key", sa.String(512), nullable=False),
        sa.Column("checksum", sa.String(64), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fraud_rate", sa.Numeric(7, 6), nullable=False, server_default="0.010000"),
        sa.Column("seed", sa.Integer(), nullable=False, server_default="42"),
        sa.Column("schema_version", sa.String(32), nullable=False, server_default="v1.0.0"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "ml_training_runs",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("dataset_id", mysql.BINARY(16), sa.ForeignKey("ml_datasets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("algorithm", sa.String(64), nullable=False),
        sa.Column("mlflow_run_id", sa.String(128), nullable=True),
        sa.Column("hyperparameters_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="QUEUED"),
        sa.Column("started_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "ml_models",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("name", sa.String(160), nullable=False, unique=True),
        sa.Column("model_type", sa.String(64), nullable=False),
        sa.Column("description", sa.String(1000), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "ml_model_versions",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("model_id", mysql.BINARY(16), sa.ForeignKey("ml_models.id", ondelete="CASCADE"), nullable=False),
        sa.Column("training_run_id", mysql.BINARY(16), sa.ForeignKey("ml_training_runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("artifact_uri", sa.String(512), nullable=False),
        sa.Column("artifact_checksum", sa.String(64), nullable=False),
        sa.Column("feature_version", sa.String(32), nullable=False, server_default="v1.0.0"),
        sa.Column("mlflow_model_uri", sa.String(512), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="CANDIDATE"),
        sa.Column("proposed_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("promoted_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.UniqueConstraint("model_id", "version", name="uq_ml_model_version"),
        **MYSQL_OPTS,
    )

    op.create_table(
        "ml_model_metrics",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("model_version_id", mysql.BINARY(16), sa.ForeignKey("ml_model_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("dataset_split", sa.String(32), nullable=False, server_default="test"),
        sa.Column("metric_name", sa.String(64), nullable=False),
        sa.Column("metric_value", sa.Numeric(18, 6), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "ml_model_deployments",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("model_version_id", mysql.BINARY(16), sa.ForeignKey("ml_model_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("environment", sa.String(32), nullable=False, server_default="SANDBOX"),
        sa.Column("deployment_status", sa.String(32), nullable=False, server_default="SHADOW"),
        sa.Column("deployed_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("deployed_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("rolled_back_at", sa.DateTime(), nullable=True),
        **MYSQL_OPTS,
    )

    op.create_table(
        "ml_drift_reports",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("model_version_id", mysql.BINARY(16), sa.ForeignKey("ml_model_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("drift_score", sa.Numeric(8, 6), nullable=False),
        sa.Column("psi_score", sa.Numeric(8, 6), nullable=False, server_default="0.000000"),
        sa.Column("ks_statistic", sa.Numeric(8, 6), nullable=False, server_default="0.000000"),
        sa.Column("missing_feature_ratio", sa.Numeric(7, 6), nullable=False, server_default="0.000000"),
        sa.Column("prediction_mean", sa.Numeric(9, 8), nullable=False, server_default="0.00000000"),
        sa.Column("alert_triggered", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("feature_drift_json", sa.JSON(), nullable=False),
        sa.Column("report_date", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    # Deferred FK from 0009 risk_assessments -> ml_model_versions
    op.create_foreign_key(
        "fk_risk_assessments_model_version",
        "risk_assessments",
        "ml_model_versions",
        ["model_version_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_risk_assessments_model_version", "risk_assessments", type_="foreignkey")
    op.drop_table("ml_drift_reports")
    op.drop_table("ml_model_deployments")
    op.drop_table("ml_model_metrics")
    op.drop_table("ml_model_versions")
    op.drop_table("ml_models")
    op.drop_table("ml_training_runs")
    op.drop_table("ml_datasets")
