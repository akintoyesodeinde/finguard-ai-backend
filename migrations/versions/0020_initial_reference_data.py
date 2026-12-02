"""0020 Initial reference data (9 system roles, permission matrix & sandbox payment providers).

Revision ID: 0020_initial_reference_data
Revises: 0019_composite_indexes_constraints
Create Date: 2026-11-24 05:49:00
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NAMESPACE = uuid.UUID("7f3b9a10-2026-4f00-8000-f1a900a10000")


def _det_id(seed: str) -> bytes:
    return uuid.uuid5(NAMESPACE, seed).bytes


ROLES = [
    ("PLATFORM_SUPER_ADMIN", "Platform-wide super administrator across FinGuard AI sandbox"),
    ("INSTITUTION_ADMIN", "Organization administrator managing users, roles, and tenant settings"),
    ("RISK_MANAGER", "Financial risk manager configuring rules, policies, and approving promotions"),
    ("FRAUD_ANALYST", "Fraud operations analyst investigating alerts and managing assigned cases"),
    ("COMPLIANCE_OFFICER", "Compliance officer investigating and resolving high-impact fraud cases"),
    ("ML_ENGINEER", "Machine learning engineer training and evaluating fraud detection models"),
    ("AUDITOR", "Read-only financial and security auditor inspecting transactions and audit logs"),
    ("INTEGRATION_CLIENT", "Machine-to-machine API client ingesting financial transactions"),
    ("DEMO_VIEWER", "Restricted read-only portfolio demonstration viewer"),
]

PERMISSIONS = [
    ("transactions:read", "View financial transactions and risk assessments", "FULL"),
    ("transactions:ingest", "Ingest financial transactions via API or CSV import", "FULL"),
    ("transactions:rescore", "Trigger re-scoring on historical transactions", "FULL"),
    ("users:manage", "Invite users, manage memberships, and assign roles", "FULL"),
    ("organizations:manage", "Create and manage organization tenant settings and integrations", "FULL"),
    ("fraud_rules:read", "View fraud detection rules and evaluation history", "FULL"),
    ("fraud_rules:configure", "Create, update, test, and publish fraud detection rules", "FULL"),
    ("risk_policies:configure", "Create, update, and activate hybrid risk scoring policies", "FULL"),
    ("alerts:read", "View and filter fraud alerts", "FULL"),
    ("alerts:manage", "Acknowledge and assign fraud alerts", "FULL"),
    ("cases:investigate", "Open, assign, comment on, and upload evidence to investigation cases", "FULL"),
    ("cases:resolve", "Resolve investigation cases and submit/verify fraud labels", "FULL"),
    ("ml:train", "Launch machine learning training runs and propose candidate models", "FULL"),
    ("ml:approve_promotion", "Approve or rollback machine learning model promotion (maker-checker)", "FULL"),
    ("ml:view_metrics", "View ML models, evaluation metrics, feature importance, and drift reports", "FULL"),
    ("analytics:read", "View financial fraud analytics dashboards", "FULL"),
    ("reports:export", "Generate and download CSV and PDF operational reports", "FULL"),
    ("audit:read", "View searchable tamper-evident audit trail", "FULL"),
    ("simulations:run", "Run controlled synthetic financial transaction simulations", "FULL"),
]

# Exact baseline permission matrix from Section 10.1 with explicit resource scopes for Limited permissions
ROLE_PERMISSION_MATRIX: dict[str, list[tuple[str, str]]] = {
    "PLATFORM_SUPER_ADMIN": [(code, "FULL") for code, _, _ in PERMISSIONS],
    "INSTITUTION_ADMIN": [
        ("transactions:read", "FULL"),
        ("transactions:ingest", "FULL"),
        ("users:manage", "FULL"),
        ("organizations:manage", "FULL"),
        ("fraud_rules:read", "FULL"),
        ("alerts:read", "FULL"),
        ("ml:view_metrics", "FULL"),
        ("analytics:read", "FULL"),
        ("reports:export", "FULL"),
        ("audit:read", "FULL"),
        ("simulations:run", "FULL"),
    ],
    "RISK_MANAGER": [
        ("transactions:read", "FULL"),
        ("transactions:ingest", "FULL"),
        ("transactions:rescore", "FULL"),
        ("fraud_rules:read", "FULL"),
        ("fraud_rules:configure", "FULL"),
        ("risk_policies:configure", "FULL"),
        ("alerts:read", "FULL"),
        ("alerts:manage", "FULL"),
        ("cases:investigate", "FULL"),
        ("cases:resolve", "FULL"),
        ("ml:approve_promotion", "FULL"),
        ("ml:view_metrics", "FULL"),
        ("analytics:read", "FULL"),
        ("reports:export", "FULL"),
        ("audit:read", "FULL"),
        ("simulations:run", "FULL"),
    ],
    "FRAUD_ANALYST": [
        ("transactions:read", "FULL"),
        ("transactions:rescore", "FULL"),
        ("fraud_rules:read", "FULL"),
        ("alerts:read", "FULL"),
        ("alerts:manage", "FULL"),
        ("cases:investigate", "FULL"),
        ("cases:resolve", "ASSIGNED_LOW_MEDIUM_ONLY"),
        ("ml:view_metrics", "FULL"),
        ("analytics:read", "FULL"),
        ("reports:export", "INVESTIGATION_OWN_ONLY"),
        ("audit:read", "OWN_ACTIVITY_ONLY"),
        ("simulations:run", "FULL"),
    ],
    "COMPLIANCE_OFFICER": [
        ("transactions:read", "FULL"),
        ("fraud_rules:read", "FULL"),
        ("alerts:read", "FULL"),
        ("alerts:manage", "FULL"),
        ("cases:investigate", "FULL"),
        ("cases:resolve", "FULL"),
        ("ml:view_metrics", "FULL"),
        ("analytics:read", "FULL"),
        ("reports:export", "FULL"),
        ("audit:read", "FULL"),
    ],
    "ML_ENGINEER": [
        ("transactions:read", "MASKED_FEATURES_ONLY"),
        ("fraud_rules:read", "FULL"),
        ("ml:train", "FULL"),
        ("ml:view_metrics", "FULL"),
        ("analytics:read", "FULL"),
        ("reports:export", "ML_EVALUATION_ONLY"),
        ("audit:read", "ML_EVENTS_ONLY"),
        ("simulations:run", "FULL"),
    ],
    "AUDITOR": [
        ("transactions:read", "FULL"),
        ("fraud_rules:read", "FULL"),
        ("alerts:read", "FULL"),
        ("ml:view_metrics", "FULL"),
        ("analytics:read", "FULL"),
        ("reports:export", "AUDIT_COMPLIANCE_ONLY"),
        ("audit:read", "FULL"),
    ],
    "INTEGRATION_CLIENT": [
        ("transactions:ingest", "FULL"),
        ("transactions:read", "OWN_INGESTED_ONLY"),
    ],
    "DEMO_VIEWER": [
        ("transactions:read", "SANDBOX_READONLY"),
        ("fraud_rules:read", "SANDBOX_READONLY"),
        ("alerts:read", "SANDBOX_READONLY"),
        ("ml:view_metrics", "SANDBOX_READONLY"),
        ("analytics:read", "SANDBOX_READONLY"),
    ],
}

PROVIDERS = [
    ("PAYSTACK_TEST", "Paystack Test Mode Sandbox", "SANDBOX_TEST", "ACTIVE"),
    ("INTERNAL_SIMULATOR", "FinGuard Internal Synthetic Simulator", "SANDBOX_TEST", "ACTIVE"),
    ("DIRECT_API", "FinGuard Direct Integration API", "SANDBOX_TEST", "ACTIVE"),
]


def upgrade() -> None:
    roles_tbl = sa.table(
        "roles",
        sa.column("id", mysql.BINARY(16)),
        sa.column("name", sa.String(64)),
        sa.column("description", sa.String(500)),
        sa.column("is_system", sa.Boolean()),
    )
    perms_tbl = sa.table(
        "permissions",
        sa.column("id", mysql.BINARY(16)),
        sa.column("code", sa.String(96)),
        sa.column("description", sa.String(500)),
        sa.column("scope_type", sa.String(32)),
    )
    rp_tbl = sa.table(
        "role_permissions",
        sa.column("role_id", mysql.BINARY(16)),
        sa.column("permission_id", mysql.BINARY(16)),
        sa.column("scope_constraint", sa.String(64)),
    )
    providers_tbl = sa.table(
        "payment_providers",
        sa.column("id", mysql.BINARY(16)),
        sa.column("provider_code", sa.String(64)),
        sa.column("display_name", sa.String(160)),
        sa.column("environment", sa.String(32)),
        sa.column("status", sa.String(32)),
    )

    op.bulk_insert(
        roles_tbl,
        [
            {"id": _det_id(f"role:{name}"), "name": name, "description": desc, "is_system": True}
            for name, desc in ROLES
        ],
    )
    op.bulk_insert(
        perms_tbl,
        [
            {
                "id": _det_id(f"perm:{code}"),
                "code": code,
                "description": desc,
                "scope_type": scope_type,
            }
            for code, desc, scope_type in PERMISSIONS
        ],
    )
    rp_rows = []
    for role_name, perm_list in ROLE_PERMISSION_MATRIX.items():
        role_id = _det_id(f"role:{role_name}")
        for perm_code, scope_constraint in perm_list:
            rp_rows.append(
                {
                    "role_id": role_id,
                    "permission_id": _det_id(f"perm:{perm_code}"),
                    "scope_constraint": scope_constraint,
                }
            )
    op.bulk_insert(rp_tbl, rp_rows)

    op.bulk_insert(
        providers_tbl,
        [
            {
                "id": _det_id(f"provider:{code}"),
                "provider_code": code,
                "display_name": name,
                "environment": env,
                "status": status,
            }
            for code, name, env, status in PROVIDERS
        ],
    )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM role_permissions"))
    op.execute(sa.text("DELETE FROM permissions"))
    op.execute(sa.text("DELETE FROM roles"))
    op.execute(sa.text("DELETE FROM payment_providers"))
