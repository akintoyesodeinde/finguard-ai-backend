"""Pure Python domain RBAC entities, roles, permissions, scopes & maker-checker policy.

Clean Architecture rule: ZERO FastAPI, SQLAlchemy, or infrastructure imports in this module.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import StrEnum


class RoleName(StrEnum):
    PLATFORM_SUPER_ADMIN = "PLATFORM_SUPER_ADMIN"
    INSTITUTION_ADMIN = "INSTITUTION_ADMIN"
    RISK_MANAGER = "RISK_MANAGER"
    FRAUD_ANALYST = "FRAUD_ANALYST"
    COMPLIANCE_OFFICER = "COMPLIANCE_OFFICER"
    ML_ENGINEER = "ML_ENGINEER"
    AUDITOR = "AUDITOR"
    INTEGRATION_CLIENT = "INTEGRATION_CLIENT"
    DEMO_VIEWER = "DEMO_VIEWER"


PRIVILEGED_ROLES: frozenset[RoleName] = frozenset(
    {
        RoleName.PLATFORM_SUPER_ADMIN,
        RoleName.INSTITUTION_ADMIN,
        RoleName.RISK_MANAGER,
        RoleName.COMPLIANCE_OFFICER,
    }
)


class PermissionCode(StrEnum):
    TRANSACTIONS_READ = "transactions:read"
    TRANSACTIONS_INGEST = "transactions:ingest"
    TRANSACTIONS_RESCORE = "transactions:rescore"
    USERS_MANAGE = "users:manage"
    ORGANIZATIONS_MANAGE = "organizations:manage"
    FRAUD_RULES_READ = "fraud_rules:read"
    FRAUD_RULES_CONFIGURE = "fraud_rules:configure"
    RISK_POLICIES_CONFIGURE = "risk_policies:configure"
    ALERTS_READ = "alerts:read"
    ALERTS_MANAGE = "alerts:manage"
    CASES_INVESTIGATE = "cases:investigate"
    CASES_RESOLVE = "cases:resolve"
    ML_TRAIN = "ml:train"
    ML_APPROVE_PROMOTION = "ml:approve_promotion"
    ML_VIEW_METRICS = "ml:view_metrics"
    ANALYTICS_READ = "analytics:read"
    REPORTS_EXPORT = "reports:export"
    AUDIT_READ = "audit:read"
    SIMULATIONS_RUN = "simulations:run"


@dataclass(frozen=True, slots=True)
class AuthenticatedPrincipal:
    """Verified actor + tenant context resolved exclusively server-side."""

    actor_id: uuid.UUID
    actor_type: str  # "USER" or "API_CLIENT"
    organization_id: uuid.UUID
    email: str
    full_name: str
    roles: frozenset[str]
    permission_scopes: dict[str, str] = field(default_factory=dict)
    is_platform_super_admin: bool = False
    mfa_verified: bool = False
    session_id: uuid.UUID | None = None
    api_client_id: uuid.UUID | None = None

    def has_permission(self, permission: PermissionCode | str) -> bool:
        if self.is_platform_super_admin:
            return True
        return str(permission) in self.permission_scopes

    def get_permission_scope(self, permission: PermissionCode | str) -> str | None:
        if self.is_platform_super_admin:
            return "FULL"
        return self.permission_scopes.get(str(permission))

    def has_role(self, role: RoleName | str) -> bool:
        return str(role) in self.roles

    def is_demo_viewer_only(self) -> bool:
        return self.roles == {RoleName.DEMO_VIEWER.value}


def check_maker_checker_distinct(
    requester_id: uuid.UUID | None, approver_id: uuid.UUID
) -> bool:
    """Return True iff requester and approver are strictly distinct users."""
    if requester_id is None:
        return True
    return requester_id != approver_id
