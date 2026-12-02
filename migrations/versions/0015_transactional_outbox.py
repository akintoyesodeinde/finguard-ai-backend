"""0015 Transactional outbox.

Revision ID: 0015_transactional_outbox
Revises: 0014_provider_events_webhooks
Create Date: 2026-11-24 05:44:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MYSQL_OPTS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}


def upgrade() -> None:
    op.create_table(
        "outbox_events",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("aggregate_type", sa.String(64), nullable=False),
        sa.Column("aggregate_id", mysql.BINARY(16), nullable=False),
        sa.Column("event_type", sa.String(96), nullable=False),
        sa.Column("event_version", sa.String(16), nullable=False, server_default="1.0"),
        sa.Column("routing_key", sa.String(96), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("correlation_id", sa.String(128), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        **MYSQL_OPTS,
    )

    op.create_table(
        "processed_events",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("consumer_name", sa.String(128), nullable=False),
        sa.Column("event_id", mysql.BINARY(16), nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), nullable=True),
        sa.Column("processed_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )


def downgrade() -> None:
    op.drop_table("processed_events")
    op.drop_table("outbox_events")
