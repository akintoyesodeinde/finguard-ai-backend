"""0006 Transactions and metadata.

Revision ID: 0006_transactions_and_metadata
Revises: 0005_devices_and_beneficiaries
Create Date: 2026-11-24 05:35:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MYSQL_OPTS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}


def upgrade() -> None:
    op.create_table(
        "transactions",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("customer_id", mysql.BINARY(16), sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provider_code", sa.String(64), nullable=False, server_default="DIRECT_API"),
        sa.Column("external_reference", sa.String(128), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="NGN"),
        sa.Column("transaction_type", sa.String(32), nullable=False, server_default="TRANSFER"),
        sa.Column("status", sa.String(32), nullable=False, server_default="RECEIVED"),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("ingested_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.CheckConstraint("amount_minor > 0", name="ck_transactions_amount_positive"),
        **MYSQL_OPTS,
    )

    op.create_table(
        "transaction_metadata",
        sa.Column("transaction_id", mysql.BINARY(16), sa.ForeignKey("transactions.id", ondelete="CASCADE"), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("country", sa.String(2), nullable=False, server_default="NG"),
        sa.Column("device_id", mysql.BINARY(16), sa.ForeignKey("customer_devices.id", ondelete="SET NULL"), nullable=True),
        sa.Column("device_reference", sa.String(128), nullable=True),
        sa.Column("beneficiary_id", mysql.BINARY(16), sa.ForeignKey("beneficiaries.id", ondelete="SET NULL"), nullable=True),
        sa.Column("beneficiary_reference", sa.String(128), nullable=True),
        sa.Column("ip_hash", sa.String(64), nullable=True),
        sa.Column("extra_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "transaction_features",
        sa.Column("transaction_id", mysql.BINARY(16), sa.ForeignKey("transactions.id", ondelete="CASCADE"), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("feature_version", sa.String(32), nullable=False),
        sa.Column("features_json", sa.JSON(), nullable=False),
        sa.Column("missing_feature_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("computed_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )


def downgrade() -> None:
    op.drop_table("transaction_features")
    op.drop_table("transaction_metadata")
    op.drop_table("transactions")
