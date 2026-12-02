"""0013 Investigation cases and evidence.

Revision ID: 0013_investigation_cases_evidence
Revises: 0012_fraud_alerts
Create Date: 2026-11-24 05:42:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MYSQL_OPTS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}


def upgrade() -> None:
    op.create_table(
        "investigation_cases",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("case_number", sa.String(64), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("assigned_to", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("priority", sa.String(16), nullable=False, server_default="MEDIUM"),
        sa.Column("status", sa.String(32), nullable=False, server_default="OPEN"),
        sa.Column("resolution_outcome", sa.String(32), nullable=True),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.Column("resolved_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.UniqueConstraint("organization_id", "case_number", name="uq_cases_org_number"),
        **MYSQL_OPTS,
    )

    op.create_table(
        "case_alerts",
        sa.Column("case_id", mysql.BINARY(16), sa.ForeignKey("investigation_cases.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("alert_id", mysql.BINARY(16), sa.ForeignKey("fraud_alerts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("linked_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "case_comments",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("case_id", mysql.BINARY(16), sa.ForeignKey("investigation_cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author_id", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("is_internal", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "case_evidence",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("case_id", mysql.BINARY(16), sa.ForeignKey("investigation_cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(128), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("object_key", sa.String(512), nullable=False),
        sa.Column("checksum", sa.String(64), nullable=False),
        sa.Column("uploaded_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "case_status_history",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("case_id", mysql.BINARY(16), sa.ForeignKey("investigation_cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("previous_status", sa.String(32), nullable=True),
        sa.Column("new_status", sa.String(32), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("changed_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("changed_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )


def downgrade() -> None:
    op.drop_table("case_status_history")
    op.drop_table("case_evidence")
    op.drop_table("case_comments")
    op.drop_table("case_alerts")
    op.drop_table("investigation_cases")
