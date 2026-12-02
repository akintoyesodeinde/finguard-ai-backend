"""0004 Customers and behavioral profiles.

Revision ID: 0004_customers_and_profiles
Revises: 0003_api_clients_and_sessions
Create Date: 2026-11-24 05:33:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MYSQL_OPTS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}


def upgrade() -> None:
    op.create_table(
        "customers",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("external_reference", sa.String(128), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("account_opened_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("country", sa.String(2), nullable=False, server_default="NG"),
        sa.Column("risk_level", sa.String(16), nullable=False, server_default="LOW"),
        sa.Column("status", sa.String(32), nullable=False, server_default="ACTIVE"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.UniqueConstraint("organization_id", "external_reference", name="uq_customers_org_extref"),
        **MYSQL_OPTS,
    )

    op.create_table(
        "customer_profiles",
        sa.Column("customer_id", mysql.BINARY(16), sa.ForeignKey("customers.id", ondelete="CASCADE"), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("average_amount", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("std_amount", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("max_amount", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("transaction_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_transaction_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("distinct_device_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("distinct_beneficiary_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("historical_anomaly_score", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("last_transaction_at", sa.DateTime(), nullable=True),
        sa.Column("last_channel", sa.String(32), nullable=True),
        sa.Column("last_country", sa.String(2), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )


def downgrade() -> None:
    op.drop_table("customer_profiles")
    op.drop_table("customers")
