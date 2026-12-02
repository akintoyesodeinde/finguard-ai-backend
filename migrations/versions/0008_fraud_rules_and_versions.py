"""0008 Fraud rules and rule versions.

Revision ID: 0008_fraud_rules_and_versions
Revises: 0007_idempotency_and_txn_history
Create Date: 2026-11-24 05:37:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MYSQL_OPTS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}


def upgrade() -> None:
    op.create_table(
        "fraud_rules",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(1000), nullable=False, server_default=""),
        sa.Column("category", sa.String(64), nullable=False, server_default="BEHAVIORAL"),
        sa.Column("status", sa.String(32), nullable=False, server_default="DRAFT"),
        sa.Column("active_version_id", mysql.BINARY(16), nullable=True),
        sa.Column("created_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.UniqueConstraint("organization_id", "code", name="uq_fraud_rules_org_code"),
        **MYSQL_OPTS,
    )

    op.create_table(
        "fraud_rule_versions",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rule_id", mysql.BINARY(16), sa.ForeignKey("fraud_rules.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("conditions_json", sa.JSON(), nullable=False),
        sa.Column("weight", sa.Numeric(5, 2), nullable=False, server_default="10.00"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("is_mandatory_override", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("override_recommendation", sa.String(32), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="DRAFT"),
        sa.Column("created_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.UniqueConstraint("rule_id", "version", name="uq_fraud_rule_version"),
        **MYSQL_OPTS,
    )

    op.create_table(
        "rule_evaluations",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("transaction_id", mysql.BINARY(16), sa.ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("assessment_id", mysql.BINARY(16), nullable=True),
        sa.Column("rule_version_id", mysql.BINARY(16), sa.ForeignKey("fraud_rule_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("matched", sa.Boolean(), nullable=False),
        sa.Column("contribution", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("evaluation_details_json", sa.JSON(), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )


def downgrade() -> None:
    op.drop_table("rule_evaluations")
    op.drop_table("fraud_rule_versions")
    op.drop_table("fraud_rules")
