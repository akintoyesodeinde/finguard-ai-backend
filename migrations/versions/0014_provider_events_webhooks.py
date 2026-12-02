"""0014 Provider events and webhooks.

Revision ID: 0014_provider_events_webhooks
Revises: 0013_investigation_cases_evidence
Create Date: 2026-11-24 05:43:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MYSQL_OPTS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}


def upgrade() -> None:
    op.create_table(
        "payment_providers",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("provider_code", sa.String(64), nullable=False, unique=True),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("environment", sa.String(32), nullable=False, server_default="SANDBOX_TEST"),
        sa.Column("status", sa.String(32), nullable=False, server_default="ACTIVE"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "organization_integrations",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider_id", mysql.BINARY(16), sa.ForeignKey("payment_providers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provider_code", sa.String(64), nullable=False),
        sa.Column("environment", sa.String(32), nullable=False, server_default="SANDBOX_TEST"),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("webhook_secret_ref", sa.String(255), nullable=False),
        sa.Column("api_key_ref", sa.String(255), nullable=False),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="ACTIVE"),
        sa.Column("created_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.CheckConstraint("environment = 'SANDBOX_TEST'", name="ck_org_integrations_sandbox_only"),
        **MYSQL_OPTS,
    )

    op.create_table(
        "provider_events",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("integration_id", mysql.BINARY(16), sa.ForeignKey("organization_integrations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("provider_code", sa.String(64), nullable=False),
        sa.Column("provider_event_id", sa.String(128), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="RECEIVED"),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("transaction_id", mysql.BINARY(16), sa.ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("received_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("processed_at", sa.DateTime(), nullable=True),
        **MYSQL_OPTS,
    )

    op.create_table(
        "webhook_deliveries",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider_event_id", mysql.BINARY(16), sa.ForeignKey("provider_events.id", ondelete="SET NULL"), nullable=True),
        sa.Column("integration_id", mysql.BINARY(16), sa.ForeignKey("organization_integrations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("external_event_id", sa.String(128), nullable=False, server_default=""),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("signature_valid", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("http_status", sa.Integer(), nullable=False, server_default="200"),
        sa.Column("received_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )


def downgrade() -> None:
    op.drop_table("webhook_deliveries")
    op.drop_table("provider_events")
    op.drop_table("organization_integrations")
    op.drop_table("payment_providers")
