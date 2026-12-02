"""Searchable, tenant-scoped tamper-evident audit log API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_permission
from app.core.database import get_db_session
from app.modules.audit.application.service import verify_audit_chain
from app.modules.audit.infrastructure.models import AuditLogModel
from app.modules.identity.domain.rbac import AuthenticatedPrincipal, PermissionCode

router = APIRouter(tags=["Audit Logs"])


@router.get("/audit-logs")
async def list_audit_logs(
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.AUDIT_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    scope = principal.get_permission_scope(PermissionCode.AUDIT_READ)
    stmt = select(AuditLogModel).where(
        AuditLogModel.organization_id == principal.organization_id
    )
    if scope == "OWN_ACTIVITY_ONLY":
        stmt = stmt.where(AuditLogModel.actor_id == principal.actor_id)
    elif scope == "ML_EVENTS_ONLY":
        stmt = stmt.where(AuditLogModel.action.like("ML_%"))

    if action:
        stmt = stmt.where(AuditLogModel.action == action)
    if resource_type:
        stmt = stmt.where(AuditLogModel.resource_type == resource_type)

    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await session.execute(
            stmt.order_by(desc(AuditLogModel.created_at), desc(AuditLogModel.id))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    return {
        "items": [
            {
                "id": str(r.id),
                "organization_id": str(r.organization_id) if r.organization_id else None,
                "actor_id": str(r.actor_id) if r.actor_id else None,
                "actor_type": r.actor_type,
                "action": r.action,
                "resource_type": r.resource_type,
                "resource_id": r.resource_id,
                "ip_address": r.ip_address,
                "correlation_id": r.correlation_id,
                "details": r.details_json,
                "event_hash": r.event_hash,
                "previous_hash": r.previous_hash,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "scope_applied": scope,
    }


@router.get("/audit-logs/verify-integrity")
async def verify_audit_integrity(
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.AUDIT_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    valid, checked_count, error = await verify_audit_chain(session, principal.organization_id)
    return {
        "organization_id": str(principal.organization_id),
        "chain_valid": valid,
        "records_verified": checked_count,
        "error": error,
        "note": "Sandbox MySQL records are hash-chained for tamper detection; production archival should mirror into WORM S3 Object Lock.",
    }
