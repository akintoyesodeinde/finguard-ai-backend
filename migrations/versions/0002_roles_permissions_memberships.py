"""0002 Roles, permissions and memberships.

Revision ID: 0002_roles_permissions_memberships
Revises: 0001_organizations_and_identity
Create Date: 2026-11-24 05:31:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MYSQL_OPTS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}


def upgrade() -> None:
    op.create_table(
        "roles",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "permissions",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("code", sa.String(96), nullable=False, unique=True),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("scope_type", sa.String(32), nullable=False, server_default="FULL"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )

    op.create_table(
        "role_permissions",
        sa.Column("role_id", mysql.BINARY(16), sa.ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("permission_id", mysql.BINARY(16), sa.ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("scope_constraint", sa.String(64), nullable=False, server_default="FULL"),
        **MYSQL_OPTS,
    )

    op.create_table(
        "organization_memberships",
        sa.Column("id", mysql.BINARY(16), primary_key=True, nullable=False),
        sa.Column("organization_id", mysql.BINARY(16), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="ACTIVE"),
        sa.Column("invited_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("invited_at", sa.DateTime(), nullable=True),
        sa.Column("joined_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        sa.UniqueConstraint("organization_id", "user_id", name="uq_org_membership"),
        **MYSQL_OPTS,
    )

    op.create_table(
        "membership_roles",
        sa.Column("membership_id", mysql.BINARY(16), sa.ForeignKey("organization_memberships.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("role_id", mysql.BINARY(16), sa.ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("assigned_by", mysql.BINARY(16), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("assigned_at", sa.DateTime(), nullable=False, server_default=sa.text("UTC_TIMESTAMP()")),
        **MYSQL_OPTS,
    )


def downgrade() -> None:
    op.drop_table("membership_roles")
    op.drop_table("organization_memberships")
    op.drop_table("role_permissions")
    op.drop_table("permissions")
    op.drop_table("roles")
