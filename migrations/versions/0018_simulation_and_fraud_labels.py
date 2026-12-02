"""0018 Simulation and fraud labels.

Revision ID: 0018_simulation_and_fraud_labels
Revises: 0017_audit_logs
Create Date: 2026-11-24 05:47:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MYSQL_OPTS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}


def upgrade() -> None:
    op.create_table(
        "simulation_runs",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scenario", sa.String(64), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=False, server_default="42"),
        sa.Column("target_count", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("processed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("flagged_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(32), nullable=False, server_default="QUEUED"),
        sa.Column("parameters_json", sa.JSON(), nullable=False),
        sa.Column("summary_json", sa.JSON(), nullable=False),
        sa.Column("started_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "fraud_labels",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("transaction_id", mysql.BINARY(16), sa.ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("case_id", mysql.BINARY(16), sa.ForeignKey("investigation_cases.id", ondelete="SET NULL"), nullable=True),
        sa.Column("label", sa.String(32), nullable=False),
        sa.Column("source", sa.String(32), nullable=False, server_default="INVESTIGATION"),
        sa.Column("verification_status", sa.String(32), nullable=False, server_default="PENDING_VERIFICATION"),
        sa.Column("submitted_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("verified_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("verified_at", sa.DateTime(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.CheckConstraint(
            "verified_by IS NULL OR verified_by <> submitted_by",
            name="ck_fraud_label_distinct_verifier",
        ),
        **MYSQL_OPTS,
    )


def downgrade() -> None:
    op.drop_table("fraud_labels")
    op.drop_table("simulation_runs")
