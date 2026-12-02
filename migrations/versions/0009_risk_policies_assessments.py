"""0009 Risk policies, assessments and maker-checker approvals.

Revision ID: 0009_risk_policies_assessments
Revises: 0008_fraud_rules_and_versions
Create Date: 2026-11-24 05:38:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MYSQL_OPTS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}


def upgrade() -> None:
    op.create_table(
        "risk_policies",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(1000), nullable=False, server_default=""),
        sa.Column("status", sa.String(32), nullable=False, server_default="DRAFT"),
        sa.Column("active_version_id", mysql.BINARY(16), nullable=True),
        sa.Column("created_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "risk_policy_versions",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("policy_id", mysql.BINARY(16), sa.ForeignKey("risk_policies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("thresholds_json", sa.JSON(), nullable=False),
        sa.Column("weights_json", sa.JSON(), nullable=False),
        sa.Column("fallback_mode", sa.String(32), nullable=False, server_default="RULES_ONLY_REVIEW"),
        sa.Column("status", sa.String(32), nullable=False, server_default="DRAFT"),
        sa.Column("created_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("activated_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.UniqueConstraint("policy_id", "version", name="uq_risk_policy_version"),
        **MYSQL_OPTS,
    )

    op.create_table(
        "risk_assessments",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("transaction_id", mysql.BINARY(16), sa.ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("model_version_id", mysql.BINARY(16), nullable=True),
        sa.Column("policy_version_id", mysql.BINARY(16), sa.ForeignKey("risk_policy_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("feature_version", sa.String(32), nullable=False, server_default="v1.0.0"),
        sa.Column("risk_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("risk_level", sa.String(16), nullable=False),
        sa.Column("fraud_probability", sa.Numeric(9, 8), nullable=True),
        sa.Column("ml_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("rules_score", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("anomaly_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("scoring_mode", sa.String(32), nullable=False, server_default="HYBRID"),
        sa.Column("scoring_latency_ms", sa.Numeric(8, 2), nullable=False, server_default="0.00"),
        sa.Column("scored_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.CheckConstraint("risk_score >= 0 AND risk_score <= 100", name="ck_risk_score_range"),
        **MYSQL_OPTS,
    )

    op.create_table(
        "risk_decisions",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("assessment_id", mysql.BINARY(16), sa.ForeignKey("risk_assessments.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("recommendation", sa.String(32), nullable=False),
        sa.Column("reason_codes", sa.JSON(), nullable=False),
        sa.Column("override_applied", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_advisory", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("decided_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "approval_requests",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("resource_type", sa.String(64), nullable=False),
        sa.Column("resource_id", mysql.BINARY(16), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="PENDING"),
        sa.Column("requested_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("approved_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("decision_notes", sa.Text(), nullable=True),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "approved_by IS NULL OR approved_by <> requested_by",
            name="ck_approval_maker_checker_distinct",
        ),
        **MYSQL_OPTS,
    )


def downgrade() -> None:
    op.drop_table("approval_requests")
    op.drop_table("risk_decisions")
    op.drop_table("risk_assessments")
    op.drop_table("risk_policy_versions")
    op.drop_table("risk_policies")
