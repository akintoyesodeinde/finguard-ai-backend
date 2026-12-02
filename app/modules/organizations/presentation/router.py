"""Organizations onboarding, tenant settings, and API client credential management routes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal, require_permission
from app.core.database import get_db_session
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.security import generate_opaque_token, hash_secret
from app.core.uuidv7 import generate_uuid7
from app.modules.audit.application.service import record_audit_event
from app.modules.identity.domain.rbac import AuthenticatedPrincipal, PermissionCode, RoleName
from app.modules.identity.infrastructure.models import (
    ApiClientModel,
    MembershipRoleModel,
    RoleModel,
)
from app.modules.organizations.infrastructure.models import (
    OrganizationMembershipModel,
    OrganizationModel,
)

router = APIRouter(tags=["Organizations & Tenants"])


class CreateOrganizationRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9-]+$")
    industry: str = Field(default="FINTECH", max_length=64)
    default_currency: str = Field(default="NGN", min_length=3, max_length=3)


class CreateApiClientRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    scopes: list[str] = Field(default_factory=lambda: ["transactions:ingest", "transactions:read"])


@router.get("/organizations")
async def list_organizations(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    if principal.is_platform_super_admin:
        orgs = (await session.execute(select(OrganizationModel))).scalars().all()
    else:
        orgs = (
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
    return {
        "items": [
            {
                "id": str(o.id),
                "name": o.name,
                "slug": o.slug,
                "status": o.status,
                "industry": o.industry,
                "default_currency": o.default_currency,
                "created_at": o.created_at.isoformat(),
            }
            for o in orgs
        ]
    }


@router.post("/organizations", status_code=status.HTTP_201_CREATED)
async def create_organization(
    body: CreateOrganizationRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.ORGANIZATIONS_MANAGE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    existing = (
        await session.execute(select(OrganizationModel).where(OrganizationModel.slug == body.slug))
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Organization slug '{body.slug}' already exists.")

    now = datetime.now(UTC).replace(tzinfo=None)
    org = OrganizationModel(
        id=generate_uuid7(),
        name=body.name,
        slug=body.slug,
        status="ACTIVE",
        industry=body.industry,
        default_currency=body.default_currency.upper(),
        settings_json={"sandbox": True},
        created_at=now,
        updated_at=now,
    )
    session.add(org)
    await session.flush()

    membership = OrganizationMembershipModel(
        id=generate_uuid7(),
        organization_id=org.id,
        user_id=principal.actor_id,
        status="ACTIVE",
        joined_at=now,
    )
    session.add(membership)
    await session.flush()

    admin_role = (
        await session.execute(
            select(RoleModel).where(RoleModel.name == RoleName.INSTITUTION_ADMIN.value)
        )
    ).scalar_one_or_none()
    if admin_role is not None:
        session.add(
            MembershipRoleModel(
                membership_id=membership.id,
                role_id=admin_role.id,
                assigned_by=principal.actor_id,
            )
        )

    await record_audit_event(
        session,
        organization_id=org.id,
        actor_id=principal.actor_id,
        action="ORGANIZATION_CREATED",
        resource_type="organization",
        resource_id=str(org.id),
        details={"name": org.name, "slug": org.slug},
    )
    await session.commit()
    return {
        "id": str(org.id),
        "name": org.name,
        "slug": org.slug,
        "status": org.status,
        "industry": org.industry,
        "default_currency": org.default_currency,
        "created_at": org.created_at.isoformat(),
    }


@router.get("/organizations/{organization_id}")
async def get_organization(
    organization_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    if organization_id != principal.organization_id and not principal.is_platform_super_admin:
        raise ForbiddenError("Cross-tenant organization access is prohibited.")
    org = await session.get(OrganizationModel, organization_id)
    if org is None:
        raise NotFoundError("Organization not found.")
    return {
        "id": str(org.id),
        "name": org.name,
        "slug": org.slug,
        "status": org.status,
        "industry": org.industry,
        "default_currency": org.default_currency,
        "settings": org.settings_json,
        "created_at": org.created_at.isoformat(),
    }


@router.get("/api-clients")
async def list_api_clients(
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.ORGANIZATIONS_MANAGE)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    clients = (
        await session.execute(
            select(ApiClientModel)
            .where(ApiClientModel.organization_id == principal.organization_id)
            .order_by(ApiClientModel.created_at.desc())
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": str(c.id),
                "name": c.name,
                "client_key_prefix": c.client_key_prefix,
                "credential_reference": c.credential_reference,
                "scopes": c.scopes_json,
                "status": c.status,
                "last_used_at": c.last_used_at.isoformat() if c.last_used_at else None,
                "created_at": c.created_at.isoformat(),
            }
            for c in clients
        ]
    }


@router.post("/api-clients", status_code=status.HTTP_201_CREATED)
async def create_api_client(
    body: CreateApiClientRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.ORGANIZATIONS_MANAGE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    prefix = f"fg_{generate_opaque_token(6).replace('-', '').replace('_', '')[:10].lower()}"
    raw_secret = generate_opaque_token(28)
    client = ApiClientModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        name=body.name,
        client_key_prefix=prefix,
        credential_reference=f"sandbox-client/{prefix}",
        secret_hash=hash_secret(raw_secret),
        scopes_json=body.scopes,
        status="ACTIVE",
        created_by=principal.actor_id,
    )
    session.add(client)
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="API_CLIENT_CREATED",
        resource_type="api_client",
        resource_id=str(client.id),
        details={"name": client.name, "prefix": prefix},
    )
    await session.commit()
    return {
        "id": str(client.id),
        "name": client.name,
        "client_key_prefix": prefix,
        "bearer_token_once": f"{prefix}.{raw_secret}",
        "scopes": client.scopes_json,
        "status": client.status,
    }


@router.post("/api-clients/{client_id}/rotate")
async def rotate_api_client(
    client_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.ORGANIZATIONS_MANAGE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    client = (
        await session.execute(
            select(ApiClientModel).where(
                ApiClientModel.id == client_id,
                ApiClientModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if client is None:
        raise NotFoundError("API client not found in active organization.")
    raw_secret = generate_opaque_token(28)
    client.secret_hash = hash_secret(raw_secret)
    client.rotated_at = datetime.now(UTC).replace(tzinfo=None)
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="API_CLIENT_ROTATED",
        resource_type="api_client",
        resource_id=str(client.id),
    )
    await session.commit()
    return {
        "id": str(client.id),
        "client_key_prefix": client.client_key_prefix,
        "bearer_token_once": f"{client.client_key_prefix}.{raw_secret}",
        "rotated_at": client.rotated_at.isoformat(),
    }
