"""Fraud alerts listing, detail, acknowledgement, and assignment endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_permission
from app.core.database import get_db_session
from app.core.exceptions import NotFoundError
from app.modules.alerts.infrastructure.models import FraudAlertModel
from app.modules.audit.application.service import record_audit_event
from app.modules.identity.domain.rbac import AuthenticatedPrincipal, PermissionCode
from app.modules.risk_scoring.infrastructure.models import RiskAssessmentModel
from app.modules.transactions.infrastructure.models import TransactionModel

router = APIRouter(tags=["Fraud Alerts"])


class AssignAlertRequest(BaseModel):
    assigned_to: uuid.UUID


@router.get("/alerts")
async def list_alerts(
    severity: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ALERTS_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    stmt = (
        select(FraudAlertModel, TransactionModel, RiskAssessmentModel)
        .join(TransactionModel, TransactionModel.id == FraudAlertModel.transaction_id)
        .join(RiskAssessmentModel, RiskAssessmentModel.id == FraudAlertModel.assessment_id)
        .where(FraudAlertModel.organization_id == principal.organization_id)
    )
    if severity:
        stmt = stmt.where(FraudAlertModel.severity == severity.upper())
    if status_filter:
        stmt = stmt.where(FraudAlertModel.status == status_filter.upper())

    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await session.execute(
            stmt.order_by(desc(FraudAlertModel.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    return {
        "items": [
            {
                "id": str(a.id),
                "transaction_id": str(a.transaction_id),
                "external_reference": t.external_reference,
                "amount_minor": t.amount_minor,
                "currency": t.currency,
                "assessment_id": str(a.assessment_id),
                "risk_score": float(ra.risk_score),
                "severity": a.severity,
                "status": a.status,
                "title": a.title,
                "summary": a.summary,
                "assigned_to": str(a.assigned_to) if a.assigned_to else None,
                "acknowledged_by": str(a.acknowledged_by) if a.acknowledged_by else None,
                "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None,
                "created_at": a.created_at.isoformat(),
            }
            for a, t, ra in rows
        ],
        "total": int(total),
        "page": page,
        "page_size": page_size,
    }


@router.get("/alerts/{alert_id}")
async def get_alert(
    alert_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ALERTS_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = (
        await session.execute(
            select(FraudAlertModel, TransactionModel, RiskAssessmentModel)
            .join(TransactionModel, TransactionModel.id == FraudAlertModel.transaction_id)
            .join(RiskAssessmentModel, RiskAssessmentModel.id == FraudAlertModel.assessment_id)
            .where(
                FraudAlertModel.id == alert_id,
                FraudAlertModel.organization_id == principal.organization_id,
            )
        )
    ).first()
    if row is None:
        raise NotFoundError("Fraud alert not found in active organization.")
    a, t, ra = row
    return {
        "id": str(a.id),
        "transaction_id": str(a.transaction_id),
        "external_reference": t.external_reference,
        "amount_minor": t.amount_minor,
        "currency": t.currency,
        "assessment_id": str(a.assessment_id),
        "risk_score": float(ra.risk_score),
        "severity": a.severity,
        "status": a.status,
        "title": a.title,
        "summary": a.summary,
        "assigned_to": str(a.assigned_to) if a.assigned_to else None,
        "acknowledged_by": str(a.acknowledged_by) if a.acknowledged_by else None,
        "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None,
        "created_at": a.created_at.isoformat(),
    }


@router.post("/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(
    alert_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.ALERTS_MANAGE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    alert = (
        await session.execute(
            select(FraudAlertModel).where(
                FraudAlertModel.id == alert_id,
                FraudAlertModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if alert is None:
        raise NotFoundError("Fraud alert not found in active organization.")

    now = datetime.now(UTC).replace(tzinfo=None)
    alert.status = "ACKNOWLEDGED"
    alert.acknowledged_by = principal.actor_id
    alert.acknowledged_at = now
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="FRAUD_ALERT_ACKNOWLEDGED",
        resource_type="fraud_alert",
        resource_id=str(alert.id),
    )
    await session.commit()
    return {
        "id": str(alert.id),
        "status": alert.status,
        "acknowledged_by": str(principal.actor_id),
        "acknowledged_at": now.isoformat(),
    }


@router.post("/alerts/{alert_id}/assign")
async def assign_alert(
    alert_id: uuid.UUID,
    body: AssignAlertRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.ALERTS_MANAGE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    alert = (
        await session.execute(
            select(FraudAlertModel).where(
                FraudAlertModel.id == alert_id,
                FraudAlertModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if alert is None:
        raise NotFoundError("Fraud alert not found in active organization.")
    alert.assigned_to = body.assigned_to
    if alert.status == "OPEN":
        alert.status = "ASSIGNED"
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="FRAUD_ALERT_ASSIGNED",
        resource_type="fraud_alert",
        resource_id=str(alert.id),
        details={"assigned_to": str(body.assigned_to)},
    )
    await session.commit()
    return {"id": str(alert.id), "status": alert.status, "assigned_to": str(body.assigned_to)}
