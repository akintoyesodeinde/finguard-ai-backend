"""Authentication, OIDC PKCE, MFA, session, user invitation & role management endpoints."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal, require_permission
from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.core.security import (
    generate_opaque_token,
    hash_secret,
    sha256_hex,
    verify_secret,
    verify_totp_code,
)
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.persistence.redis_cache import get_redis_cache
from app.modules.audit.application.service import record_audit_event
from app.modules.identity.application.oidc_provider import OIDCProviderClient
from app.modules.identity.domain.rbac import (
    AuthenticatedPrincipal,
    PermissionCode,
)
from app.modules.identity.infrastructure.models import (
    MembershipRoleModel,
    RoleModel,
    UserModel,
    UserSessionModel,
)
from app.modules.organizations.infrastructure.models import (
    OrganizationMembershipModel,
    OrganizationModel,
)

router = APIRouter(tags=["Authentication & Identity"])

# In-memory fallback for PKCE state when Redis is temporarily unreachable during dev/tests
_FALLBACK_PKCE_STATE: dict[str, dict[str, Any]] = {}


class SandboxLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    mfa_code: str | None = Field(default=None, max_length=12)
    organization_id: uuid.UUID | None = None


class SwitchOrgRequest(BaseModel):
    organization_id: uuid.UUID


class MFAVerifyRequest(BaseModel):
    code: str = Field(min_length=6, max_length=12)


class InviteUserRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    roles: list[str] = Field(min_length=1)
    initial_password: str | None = Field(default=None, min_length=10, max_length=128)


class UpdateUserRolesRequest(BaseModel):
    roles: list[str] = Field(min_length=1)


def _set_session_cookies(response: Response, raw_session_token: str, raw_csrf_token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.SESSION_COOKIE_NAME,
        value=raw_session_token,
        max_age=settings.SESSION_TTL_SECONDS,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        path="/",
    )
    response.set_cookie(
        key=settings.CSRF_COOKIE_NAME,
        value=raw_csrf_token,
        max_age=settings.SESSION_TTL_SECONDS,
        httponly=False,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        path="/",
    )


async def _create_server_session(
    session: AsyncSession,
    *,
    user: UserModel,
    active_org_id: uuid.UUID,
    request: Request,
    mfa_verified: bool = False,
    oidc_id_token_hint: str | None = None,
) -> tuple[str, str, UserSessionModel]:
    settings = get_settings()
    raw_session_token = generate_opaque_token(32)
    raw_csrf_token = generate_opaque_token(24)
    now = datetime.now(UTC).replace(tzinfo=None)
    expires_at = now + timedelta(seconds=settings.SESSION_TTL_SECONDS)

    user_session = UserSessionModel(
        id=generate_uuid7(),
        user_id=user.id,
        active_organization_id=active_org_id,
        session_token_hash=sha256_hex(raw_session_token),
        csrf_token_hash=sha256_hex(raw_csrf_token),
        oidc_id_token_hint=oidc_id_token_hint,
        mfa_verified=mfa_verified,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent", "")[:500],
        expires_at=expires_at,
        created_at=now,
        last_seen_at=now,
    )
    user.last_login_at = now
    session.add(user_session)
    return raw_session_token, raw_csrf_token, user_session


@router.get("/auth/login")
async def auth_login(
    redirect: bool = Query(default=False, description="Redirect directly to OIDC IdP if true"),
) -> Any:
    """Initiate standards-based OAuth 2.0 / OIDC Authorization Code Flow with PKCE (S256)."""
    oidc = OIDCProviderClient()
    auth_req = oidc.create_authorization_request()
    payload = {
        "code_verifier": auth_req.code_verifier,
        "nonce": auth_req.nonce,
    }
    stored = await get_redis_cache().store_pkce_state(auth_req.state, payload, ttl=600)
    if not stored:
        _FALLBACK_PKCE_STATE[auth_req.state] = payload

    if redirect:
        return RedirectResponse(url=auth_req.authorization_url, status_code=status.HTTP_302_FOUND)

    return {
        "provider": get_settings().OIDC_PROVIDER,
        "authorization_url": auth_req.authorization_url,
        "state": auth_req.state,
        "pkce_method": "S256",
    }


@router.get("/auth/callback")
async def auth_callback(
    request: Request,
    code: str = Query(...),
    state: str = Query(...),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    """Complete OIDC PKCE callback, issue HttpOnly server session cookie, redirect to dashboard."""
    state_data = await get_redis_cache().pop_pkce_state(state)
    if state_data is None:
        state_data = _FALLBACK_PKCE_STATE.pop(state, None)
    if state_data is None:
        raise UnauthorizedError("Invalid or expired OIDC PKCE state parameter.")

    oidc = OIDCProviderClient()
    token_result = await oidc.exchange_code(
        code=code,
        code_verifier=state_data["code_verifier"],
        expected_nonce=state_data.get("nonce"),
    )
    claims = token_result["claims"]
    sub = str(claims["sub"])
    email = str(claims.get("email", f"{sub}@finguard.example")).lower()
    full_name = str(claims.get("name") or claims.get("preferred_username") or email)

    user = (
        await session.execute(
            select(UserModel).where((UserModel.identity_subject == sub) | (UserModel.email == email))
        )
    ).scalar_one_or_none()
    if user is None:
        raise UnauthorizedError(
            "Authenticated OIDC user is not provisioned in FinGuard AI. Contact Institution Admin."
        )
    if user.identity_subject != sub:
        user.identity_subject = sub
    if not user.full_name:
        user.full_name = full_name

    membership = (
        await session.execute(
            select(OrganizationMembershipModel).where(
                OrganizationMembershipModel.user_id == user.id,
                OrganizationMembershipModel.status == "ACTIVE",
            )
        )
    ).scalars().first()
    if membership is None:
        raise ForbiddenError("User has no active organization membership.")

    amr = claims.get("amr") or []
    mfa_verified = ("mfa" in amr) or ("otp" in amr) or (not user.mfa_enabled)

    raw_session, raw_csrf, _ = await _create_server_session(
        session,
        user=user,
        active_org_id=membership.organization_id,
        request=request,
        mfa_verified=mfa_verified,
        oidc_id_token_hint=token_result.get("id_token"),
    )
    await record_audit_event(
        session,
        organization_id=membership.organization_id,
        actor_id=user.id,
        action="AUTH_OIDC_LOGIN",
        resource_type="user_session",
        resource_id=str(user.id),
        ip_address=request.client.host if request.client else None,
        details={"provider": get_settings().OIDC_PROVIDER, "mfa_verified": mfa_verified},
    )
    await session.commit()

    redirect_resp = RedirectResponse(
        url=f"{get_settings().FRONTEND_BASE_URL.rstrip('/')}/dashboard",
        status_code=status.HTTP_302_FOUND,
    )
    _set_session_cookies(redirect_resp, raw_session, raw_csrf)
    return redirect_resp


@router.get("/auth/sandbox-demo-accounts")
async def auth_sandbox_demo_accounts() -> dict[str, Any]:
    """Return seeded demo usernames & sandbox password strictly in controlled sandbox mode."""
    settings = get_settings()
    if not (settings.SANDBOX_MODE and settings.ALLOW_LOCAL_DEMO_PASSWORD_LOGIN):
        return {"enabled": False, "accounts": []}

    demo_password = settings.SANDBOX_DEMO_PASSWORD.strip()
    if not demo_password:
        creds_path = Path(settings.LOCAL_STORAGE_PATH) / "sandbox_demo_credentials.json"
        if creds_path.is_file():
            try:
                raw = json.loads(creds_path.read_text(encoding="utf-8"))
                demo_password = str(raw.get("demo_password_generated") or "").strip()
            except Exception:
                demo_password = ""

    if not demo_password:
        return {"enabled": False, "accounts": []}

    seeded_roles = [
        ("admin@finguard.example", "Institution Admin", "INSTITUTION_ADMIN"),
        ("risk@finguard.example", "Risk Manager", "RISK_MANAGER"),
        ("analyst@finguard.example", "Fraud Analyst", "FRAUD_ANALYST"),
        ("compliance@finguard.example", "Compliance Officer", "COMPLIANCE_OFFICER"),
        ("ml@finguard.example", "ML Engineer", "ML_ENGINEER"),
        ("auditor@finguard.example", "Auditor", "AUDITOR"),
        ("demo@finguard.example", "Demo Viewer", "DEMO_VIEWER"),
    ]
    return {
        "enabled": True,
        "environment": "SANDBOX",
        "accounts": [
            {
                "email": email,
                "role_label": label,
                "role_code": role_code,
                "password": demo_password,
            }
            for email, label, role_code in seeded_roles
        ],
    }


@router.post("/auth/sandbox-login")
async def auth_sandbox_login(
    body: SandboxLoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Sandbox-only credential login issuing the exact same HttpOnly server-managed session."""
    settings = get_settings()
    if not (settings.SANDBOX_MODE and settings.ALLOW_LOCAL_DEMO_PASSWORD_LOGIN):
        raise ForbiddenError("Direct sandbox password login is disabled in this environment.")

    user = (
        await session.execute(
            select(UserModel).where(
                UserModel.email == body.email.lower(),
                UserModel.status == "ACTIVE",
            )
        )
    ).scalar_one_or_none()
    if user is None or not user.password_hash or not verify_secret(user.password_hash, body.password):
        raise UnauthorizedError("Invalid email or password.")

    mfa_verified = True
    if user.mfa_enabled and user.mfa_secret:
        if not body.mfa_code or not verify_totp_code(user.mfa_secret, body.mfa_code):
            raise UnauthorizedError(
                "MFA verification code is required or invalid for this privileged account."
            )
        mfa_verified = True

    memberships = (
        await session.execute(
            select(OrganizationMembershipModel).where(
                OrganizationMembershipModel.user_id == user.id,
                OrganizationMembershipModel.status == "ACTIVE",
            )
        )
    ).scalars().all()
    if not memberships:
        raise ForbiddenError("Account has no active organization membership.")

    active_org_id = memberships[0].organization_id
    if body.organization_id:
        if not any(m.organization_id == body.organization_id for m in memberships):
            raise ForbiddenError("Requested organization is not linked to this account.")
        active_org_id = body.organization_id

    raw_session, raw_csrf, user_session = await _create_server_session(
        session,
        user=user,
        active_org_id=active_org_id,
        request=request,
        mfa_verified=mfa_verified,
    )
    await record_audit_event(
        session,
        organization_id=active_org_id,
        actor_id=user.id,
        action="AUTH_SANDBOX_LOGIN",
        resource_type="user_session",
        resource_id=str(user_session.id),
        ip_address=request.client.host if request.client else None,
        details={"email": user.email, "mfa_verified": mfa_verified},
    )
    await session.commit()

    _set_session_cookies(response, raw_session, raw_csrf)
    return {
        "authenticated": True,
        "user_id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "organization_id": str(active_org_id),
        "mfa_verified": mfa_verified,
        "csrf_token": raw_csrf,
        "environment": "SANDBOX",
    }


@router.post("/auth/mfa/verify")
async def verify_mfa(
    body: MFAVerifyRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    if principal.session_id is None:
        raise ForbiddenError("MFA verification applies only to interactive user sessions.")
    user = await session.get(UserModel, principal.actor_id)
    user_session = await session.get(UserSessionModel, principal.session_id)
    if user is None or user_session is None:
        raise UnauthorizedError("Active user session not found.")
    if user.mfa_secret and not verify_totp_code(user.mfa_secret, body.code):
        raise UnauthorizedError("Invalid TOTP MFA code.")
    user_session.mfa_verified = True
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="AUTH_MFA_VERIFIED",
        resource_type="user_session",
        resource_id=str(user_session.id),
    )
    await session.commit()
    return {"mfa_verified": True}


@router.post("/auth/logout")
async def auth_logout(
    request: Request,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    if principal.session_id is not None:
        user_session = await session.get(UserSessionModel, principal.session_id)
        if user_session is not None:
            user_session.revoked_at = datetime.now(UTC).replace(tzinfo=None)
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="AUTH_LOGOUT",
        resource_type="user_session",
        resource_id=str(principal.session_id) if principal.session_id else None,
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    response.delete_cookie(settings.SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(settings.CSRF_COOKIE_NAME, path="/")
    return {"logged_out": True}


@router.get("/auth/me")
async def auth_me(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    org_rows = (
        await session.execute(
            select(OrganizationModel)
            .join(
                OrganizationMembershipModel,
                OrganizationMembershipModel.organization_id == OrganizationModel.id,
            )
            .where(
                OrganizationMembershipModel.user_id == principal.actor_id,
                OrganizationMembershipModel.status == "ACTIVE",
            )
        )
    ).scalars().all()
    active_org = await session.get(OrganizationModel, principal.organization_id)
    settings = get_settings()
    return {
        "user": {
            "id": str(principal.actor_id),
            "email": principal.email,
            "full_name": principal.full_name,
            "actor_type": principal.actor_type,
            "is_platform_super_admin": principal.is_platform_super_admin,
            "mfa_verified": principal.mfa_verified,
        },
        "active_organization": {
            "id": str(principal.organization_id),
            "name": active_org.name if active_org else "",
            "slug": active_org.slug if active_org else "",
            "default_currency": active_org.default_currency if active_org else "NGN",
        },
        "organizations": [
            {
                "id": str(org.id),
                "name": org.name,
                "slug": org.slug,
                "default_currency": org.default_currency,
            }
            for org in org_rows
        ],
        "roles": sorted(principal.roles),
        "permissions": principal.permission_scopes,
        "csrf_token": request.cookies.get(settings.CSRF_COOKIE_NAME),
        "environment": "SANDBOX",
    }


@router.post("/auth/switch-organization")
async def switch_organization(
    body: SwitchOrgRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    if principal.session_id is None:
        raise ForbiddenError("Organization switching requires an interactive session.")

    membership = (
        await session.execute(
            select(OrganizationMembershipModel).where(
                OrganizationMembershipModel.organization_id == body.organization_id,
                OrganizationMembershipModel.user_id == principal.actor_id,
                OrganizationMembershipModel.status == "ACTIVE",
            )
        )
    ).scalar_one_or_none()
    if membership is None and not principal.is_platform_super_admin:
        raise ForbiddenError("You do not have an active membership in the requested organization.")

    user_session = await session.get(UserSessionModel, principal.session_id)
    if user_session is None:
        raise UnauthorizedError("Active session not found.")
    user_session.active_organization_id = body.organization_id
    await record_audit_event(
        session,
        organization_id=body.organization_id,
        actor_id=principal.actor_id,
        action="AUTH_SWITCH_ORGANIZATION",
        resource_type="organization",
        resource_id=str(body.organization_id),
    )
    await session.commit()
    return {"active_organization_id": str(body.organization_id)}


@router.get("/users")
async def list_users(
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.USERS_MANAGE)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(UserModel, OrganizationMembershipModel)
            .join(OrganizationMembershipModel, OrganizationMembershipModel.user_id == UserModel.id)
            .where(OrganizationMembershipModel.organization_id == principal.organization_id)
            .order_by(UserModel.created_at.desc())
        )
    ).all()

    items = []
    for user, membership in rows:
        role_names = (
            await session.execute(
                select(RoleModel.name)
                .join(MembershipRoleModel, MembershipRoleModel.role_id == RoleModel.id)
                .where(MembershipRoleModel.membership_id == membership.id)
            )
        ).scalars().all()
        items.append(
            {
                "id": str(user.id),
                "email": user.email,
                "full_name": user.full_name,
                "status": user.status,
                "membership_status": membership.status,
                "mfa_enabled": user.mfa_enabled,
                "roles": sorted(role_names),
                "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
                "created_at": user.created_at.isoformat(),
            }
        )
    return {"items": items, "total": len(items)}


@router.post("/users/invitations", status_code=status.HTTP_201_CREATED)
async def invite_user(
    body: InviteUserRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.USERS_MANAGE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    role_rows = (
        await session.execute(select(RoleModel).where(RoleModel.name.in_(body.roles)))
    ).scalars().all()
    if len(role_rows) != len(set(body.roles)):
        raise NotFoundError("One or more specified roles do not exist.")
    if any(r.name == "PLATFORM_SUPER_ADMIN" for r in role_rows) and not principal.is_platform_super_admin:
        raise ForbiddenError("Only Platform Super Admins can grant PLATFORM_SUPER_ADMIN.")

    email_norm = body.email.lower()
    user = (
        await session.execute(select(UserModel).where(UserModel.email == email_norm))
    ).scalar_one_or_none()
    now = datetime.now(UTC).replace(tzinfo=None)
    if user is None:
        user = UserModel(
            id=generate_uuid7(),
            identity_subject=f"invited:{generate_uuid7()}",
            email=email_norm,
            full_name=body.full_name,
            password_hash=hash_secret(body.initial_password) if body.initial_password else None,
            status="ACTIVE",
        )
        session.add(user)
        await session.flush()

    existing_membership = (
        await session.execute(
            select(OrganizationMembershipModel).where(
                OrganizationMembershipModel.organization_id == principal.organization_id,
                OrganizationMembershipModel.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if existing_membership is not None:
        raise ConflictError("User already holds a membership in this organization.")

    membership = OrganizationMembershipModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        user_id=user.id,
        status="ACTIVE",
        invited_by=principal.actor_id,
        invited_at=now,
        joined_at=now,
    )
    session.add(membership)
    await session.flush()

    for role in role_rows:
        session.add(
            MembershipRoleModel(
                membership_id=membership.id,
                role_id=role.id,
                assigned_by=principal.actor_id,
            )
        )

    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="USER_INVITED",
        resource_type="user",
        resource_id=str(user.id),
        details={"email": user.email, "roles": sorted(r.name for r in role_rows)},
    )
    await session.commit()
    return {
        "user_id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "organization_id": str(principal.organization_id),
        "roles": sorted(r.name for r in role_rows),
        "status": membership.status,
    }


@router.patch("/users/{user_id}/roles")
async def update_user_roles(
    user_id: uuid.UUID,
    body: UpdateUserRolesRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.USERS_MANAGE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    membership = (
        await session.execute(
            select(OrganizationMembershipModel).where(
                OrganizationMembershipModel.organization_id == principal.organization_id,
                OrganizationMembershipModel.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise NotFoundError("User membership not found in active organization.")

    role_rows = (
        await session.execute(select(RoleModel).where(RoleModel.name.in_(body.roles)))
    ).scalars().all()
    if len(role_rows) != len(set(body.roles)):
        raise NotFoundError("One or more requested roles do not exist.")
    if any(r.name == "PLATFORM_SUPER_ADMIN" for r in role_rows) and not principal.is_platform_super_admin:
        raise ForbiddenError("Cannot assign PLATFORM_SUPER_ADMIN without super admin privileges.")

    await session.execute(
        delete(MembershipRoleModel).where(MembershipRoleModel.membership_id == membership.id)
    )
    for role in role_rows:
        session.add(
            MembershipRoleModel(
                membership_id=membership.id,
                role_id=role.id,
                assigned_by=principal.actor_id,
            )
        )

    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="USER_ROLES_UPDATED",
        resource_type="user",
        resource_id=str(user_id),
        details={"roles": sorted(r.name for r in role_rows)},
    )
    await session.commit()
    return {"user_id": str(user_id), "roles": sorted(r.name for r in role_rows)}
