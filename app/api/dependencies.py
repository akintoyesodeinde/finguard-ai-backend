"""FastAPI authentication, CSRF, tenant-context, and RBAC dependencies."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.security import constant_time_equals, sha256_hex, verify_secret
from app.modules.identity.domain.rbac import (
    AuthenticatedPrincipal,
    PermissionCode,
    RoleName,
)
from app.modules.identity.infrastructure.models import (
    ApiClientModel,
    MembershipRoleModel,
    PermissionModel,
    RoleModel,
    RolePermissionModel,
    UserModel,
    UserSessionModel,
)
from app.modules.organizations.infrastructure.models import (
    OrganizationMembershipModel,
    OrganizationModel,
)


async def _load_user_org_permissions(
    session: AsyncSession,
    *,
    user: UserModel,
    organization_id: uuid.UUID,
) -> tuple[frozenset[str], dict[str, str]]:
    """Verify active membership in organization_id and load roles + permission scopes."""
    membership = (
        await session.execute(
            select(OrganizationMembershipModel).where(
                OrganizationMembershipModel.organization_id == organization_id,
                OrganizationMembershipModel.user_id == user.id,
                OrganizationMembershipModel.status == "ACTIVE",
            )
        )
    ).scalar_one_or_none()

    if membership is None:
        if user.is_platform_super_admin:
            org = (
                await session.execute(
                    select(OrganizationModel).where(OrganizationModel.id == organization_id)
                )
            ).scalar_one_or_none()
            if org is None:
                raise ForbiddenError("Target organization does not exist.")
            return frozenset({RoleName.PLATFORM_SUPER_ADMIN.value}), {
                p.value: "FULL" for p in PermissionCode
            }
        raise ForbiddenError(
            "Cross-tenant access denied: user does not hold an active membership in this organization."
        )

    role_rows = (
        await session.execute(
            select(RoleModel)
            .join(MembershipRoleModel, MembershipRoleModel.role_id == RoleModel.id)
            .where(MembershipRoleModel.membership_id == membership.id)
        )
    ).scalars().all()
    role_ids = [r.id for r in role_rows]
    role_names = frozenset(r.name for r in role_rows)

    permission_scopes: dict[str, str] = {}
    if role_ids:
        rp_rows = (
            await session.execute(
                select(PermissionModel.code, RolePermissionModel.scope_constraint)
                .join(RolePermissionModel, RolePermissionModel.permission_id == PermissionModel.id)
                .where(RolePermissionModel.role_id.in_(role_ids))
            )
        ).all()
        for code, scope in rp_rows:
            # FULL supersedes narrower scopes if user has multiple roles
            if permission_scopes.get(code) != "FULL":
                permission_scopes[code] = scope

    return role_names, permission_scopes


async def _authenticate_api_client(
    session: AsyncSession,
    bearer_token: str,
    requested_org_header: str | None,
) -> AuthenticatedPrincipal:
    """Authenticate machine-to-machine API client using prefix.secret bearer credential."""
    if "." not in bearer_token:
        raise UnauthorizedError("Invalid API client bearer token format.")
    prefix, raw_secret = bearer_token.split(".", 1)
    client = (
        await session.execute(
            select(ApiClientModel).where(
                ApiClientModel.client_key_prefix == prefix,
                ApiClientModel.status == "ACTIVE",
            )
        )
    ).scalar_one_or_none()

    if client is None or not verify_secret(client.secret_hash, raw_secret):
        raise UnauthorizedError("Invalid or revoked API client credentials.")

    if requested_org_header:
        try:
            header_org = uuid.UUID(requested_org_header)
        except ValueError as exc:
            raise ForbiddenError("Invalid X-Organization-ID header.") from exc
        if header_org != client.organization_id:
            raise ForbiddenError("Cross-tenant access denied for API client.")

    client.last_used_at = datetime.now(UTC).replace(tzinfo=None)
    scopes = {s: "FULL" for s in (client.scopes_json or ["transactions:ingest", "transactions:read"])}
    return AuthenticatedPrincipal(
        actor_id=client.id,
        actor_type="API_CLIENT",
        organization_id=client.organization_id,
        email=f"{client.client_key_prefix}@api.finguard.internal",
        full_name=client.name,
        roles=frozenset({RoleName.INTEGRATION_CLIENT.value}),
        permission_scopes=scopes,
        is_platform_super_admin=False,
        mfa_verified=True,
        api_client_id=client.id,
    )


async def get_current_principal(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> AuthenticatedPrincipal:
    """Resolve authenticated principal from HttpOnly server session cookie or API client Bearer."""
    settings = get_settings()
    requested_org_header = request.headers.get("X-Organization-ID")

    # 1. Machine-to-machine API client Bearer authentication
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if not token:
            raise UnauthorizedError("Empty bearer token.")
        return await _authenticate_api_client(session, token, requested_org_header)

    # 2. Server-managed HttpOnly session cookie
    raw_session_token = request.cookies.get(settings.SESSION_COOKIE_NAME)
    if not raw_session_token:
        raise UnauthorizedError("Authentication session cookie or Bearer token required.")

    token_hash = sha256_hex(raw_session_token)
    now = datetime.now(UTC).replace(tzinfo=None)
    user_session = (
        await session.execute(
            select(UserSessionModel).where(
                UserSessionModel.session_token_hash == token_hash,
                UserSessionModel.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    if user_session is None or user_session.expires_at <= now:
        raise UnauthorizedError("Session is invalid, revoked, or expired.")

    # Enforce CSRF double-submit token on state-changing browser cookie requests
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        csrf_header = request.headers.get("X-CSRF-Token", "")
        if not csrf_header or not constant_time_equals(
            sha256_hex(csrf_header), user_session.csrf_token_hash
        ):
            raise ForbiddenError("Missing or invalid CSRF protection token.")

    user = (
        await session.execute(
            select(UserModel).where(
                UserModel.id == user_session.user_id,
                UserModel.status == "ACTIVE",
            )
        )
    ).scalar_one_or_none()
    if user is None:
        raise UnauthorizedError("User account is disabled or missing.")

    target_org_id = user_session.active_organization_id
    if requested_org_header:
        try:
            target_org_id = uuid.UUID(requested_org_header)
        except ValueError as exc:
            raise ForbiddenError("Invalid X-Organization-ID header.") from exc

    if target_org_id is None:
        first_membership = (
            await session.execute(
                select(OrganizationMembershipModel).where(
                    OrganizationMembershipModel.user_id == user.id,
                    OrganizationMembershipModel.status == "ACTIVE",
                )
            )
        ).scalars().first()
        if first_membership is None:
            raise ForbiddenError("User does not belong to any active organization.")
        target_org_id = first_membership.organization_id

    roles, permission_scopes = await _load_user_org_permissions(
        session, user=user, organization_id=target_org_id
    )
    user_session.last_seen_at = now

    return AuthenticatedPrincipal(
        actor_id=user.id,
        actor_type="USER",
        organization_id=target_org_id,
        email=user.email,
        full_name=user.full_name,
        roles=roles,
        permission_scopes=permission_scopes,
        is_platform_super_admin=user.is_platform_super_admin,
        mfa_verified=user_session.mfa_verified,
        session_id=user_session.id,
    )


def require_permission(
    permission: PermissionCode,
    *,
    disallow_demo_viewer: bool = False,
) -> Callable[..., Awaitable[AuthenticatedPrincipal]]:
    """Dependency factory enforcing fine-grained RBAC permissions."""

    async def _guard(
        principal: AuthenticatedPrincipal = Depends(get_current_principal),
    ) -> AuthenticatedPrincipal:
        if disallow_demo_viewer and principal.is_demo_viewer_only():
            raise ForbiddenError("Demo viewer accounts are restricted to read-only access.")
        if not principal.has_permission(permission):
            raise ForbiddenError(
                f"Role(s) {sorted(principal.roles)} lack required permission '{permission.value}'."
            )
        return principal

    return _guard
