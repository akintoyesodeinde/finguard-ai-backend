"""0005 Devices and beneficiaries.

Revision ID: 0005_devices_and_beneficiaries
Revises: 0004_customers_and_profiles
Create Date: 2026-11-24 05:34:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MYSQL_OPTS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}


def upgrade() -> None:
    op.create_table(
        "customer_devices",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("customer_id", mysql.BINARY(16), sa.ForeignKey("customers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("fingerprint_hash", sa.String(64), nullable=False),
        sa.Column("device_label", sa.String(128), nullable=False),
        sa.Column("is_trusted", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.UniqueConstraint("organization_id", "customer_id", "fingerprint_hash", name="uq_customer_device_fp"),
        **MYSQL_OPTS,
    )

    op.create_table(
        "beneficiaries",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("customer_id", mysql.BINARY(16), sa.ForeignKey("customers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("beneficiary_reference_hash", sa.String(64), nullable=False),
        sa.Column("beneficiary_alias", sa.String(128), nullable=False),
        sa.Column("country", sa.String(2), nullable=False, server_default="NG"),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.UniqueConstraint("organization_id", "customer_id", "beneficiary_reference_hash", name="uq_customer_beneficiary_hash"),
        **MYSQL_OPTS,
    )


def downgrade() -> None:
    op.drop_table("beneficiaries")
    op.drop_table("customer_devices")
