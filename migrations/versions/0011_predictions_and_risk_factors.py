"""0011 Predictions and risk factors.

Revision ID: 0011_predictions_and_risk_factors
Revises: 0010_machine_learning_registry
Create Date: 2026-11-24 05:40:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MYSQL_OPTS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}


def upgrade() -> None:
    op.create_table(
        "ml_predictions",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("transaction_id", mysql.BINARY(16), sa.ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("assessment_id", mysql.BINARY(16), sa.ForeignKey("risk_assessments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("model_version_id", mysql.BINARY(16), sa.ForeignKey("ml_model_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("probability", sa.Numeric(9, 8), nullable=False),
        sa.Column("anomaly_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("inference_latency_ms", sa.Numeric(8, 2), nullable=False, server_default="0.00"),
        sa.Column("shap_values_json", sa.JSON(), nullable=False),
        sa.Column("predicted_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "risk_factors",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("assessment_id", mysql.BINARY(16), sa.ForeignKey("risk_assessments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("factor_code", sa.String(64), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False, server_default="RULE"),
        sa.Column("feature_name", sa.String(64), nullable=True),
        sa.Column("contribution", sa.Numeric(8, 4), nullable=False),
        sa.Column("direction", sa.String(16), nullable=False, server_default="INCREASES_RISK"),
        sa.Column("description", sa.String(500), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )


def downgrade() -> None:
    op.drop_table("risk_factors")
    op.drop_table("ml_predictions")
