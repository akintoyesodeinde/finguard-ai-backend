"""Risk policy management, maker-checker approval queue, and sandbox risk simulation API."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal, require_permission
from app.core.database import get_db_session
from app.core.exceptions import (
    ConflictError,
    MakerCheckerViolationError,
    NotFoundError,
    ValidationDomainError,
)
from app.core.uuidv7 import generate_uuid7
from app.modules.audit.application.service import record_audit_event
from app.modules.identity.domain.rbac import (
    AuthenticatedPrincipal,
    PermissionCode,
    check_maker_checker_distinct,
)
from app.modules.risk_scoring.domain.engine import RiskPolicyConfig, compute_hybrid_risk
from app.modules.risk_scoring.infrastructure.models import (
    ApprovalRequestModel,
    RiskPolicyModel,
    RiskPolicyVersionModel,
)

router = APIRouter(tags=["Risk Policies & Approvals"])


class CreateRiskPolicyRequest(BaseModel):
    name: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=1000)
    weights: dict[str, float] = Field(
        default_factory=lambda: {"ml": 0.60, "rules": 0.25, "anomaly": 0.15}
    )
    thresholds: dict[str, float] = Field(
        default_factory=lambda: {"low_max": 29.99, "medium_max": 59.99, "high_max": 79.99}
    )
    fallback_mode: str = Field(default="RULES_ONLY_REVIEW")


class ApprovalDecisionRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=1000)


class SimulateRiskPreviewRequest(BaseModel):
    ml_score: float = Field(ge=0.0, le=100.0)
    rules_score: float = Field(ge=0.0, le=100.0)
    anomaly_score: float = Field(ge=0.0, le=100.0)
    ml_weight: float = Field(default=0.60, ge=0.0, le=1.0)
    rules_weight: float = Field(default=0.25, ge=0.0, le=1.0)
    anomaly_weight: float = Field(default=0.15, ge=0.0, le=1.0)
    mandatory_override: bool = False


@router.get("/risk-policies")
async def list_risk_policies(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    policies = (
        await session.execute(
            select(RiskPolicyModel)
            .where(RiskPolicyModel.organization_id == principal.organization_id)
            .order_by(desc(RiskPolicyModel.created_at))
        )
    ).scalars().all()

    items = []
    for p in policies:
        ver = (
            await session.execute(
                select(RiskPolicyVersionModel)
                .where(RiskPolicyVersionModel.policy_id == p.id)
                .order_by(desc(RiskPolicyVersionModel.version))
                .limit(1)
            )
        ).scalar_one_or_none()
        items.append(
            {
                "id": str(p.id),
                "name": p.name,
                "description": p.description,
                "status": p.status,
                "version": ver.version if ver else 0,
                "weights": ver.weights_json if ver else {},
                "thresholds": ver.thresholds_json if ver else {},
                "fallback_mode": ver.fallback_mode if ver else "RULES_ONLY_REVIEW",
                "created_by": str(p.created_by) if p.created_by else None,
                "updated_at": p.updated_at.isoformat(),
            }
        )
    return {"items": items, "total": len(items)}


@router.post("/risk-policies", status_code=status.HTTP_201_CREATED)
async def create_risk_policy(
    body: CreateRiskPolicyRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.RISK_POLICIES_CONFIGURE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        cfg = RiskPolicyConfig(
            ml_weight=Decimal(str(body.weights.get("ml", 0.60))),
            rules_weight=Decimal(str(body.weights.get("rules", 0.25))),
            anomaly_weight=Decimal(str(body.weights.get("anomaly", 0.15))),
            low_max=Decimal(str(body.thresholds.get("low_max", 29.99))),
            medium_max=Decimal(str(body.thresholds.get("medium_max", 59.99))),
            high_max=Decimal(str(body.thresholds.get("high_max", 79.99))),
            fallback_mode=body.fallback_mode,
        )
        cfg.validate()
    except ValueError as exc:
        raise ValidationDomainError(str(exc)) from exc

    policy = RiskPolicyModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        name=body.name,
        description=body.description,
        status="PENDING_APPROVAL",
        created_by=principal.actor_id,
    )
    session.add(policy)
    await session.flush()

    ver = RiskPolicyVersionModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        policy_id=policy.id,
        version=1,
        thresholds_json=body.thresholds,
        weights_json=body.weights,
        fallback_mode=body.fallback_mode,
        status="PENDING_APPROVAL",
        created_by=principal.actor_id,
    )
    session.add(ver)

    approval = ApprovalRequestModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        resource_type="risk_policy",
        resource_id=policy.id,
        action="ACTIVATE_RISK_POLICY",
        status="PENDING",
        requested_by=principal.actor_id,
        payload_json={"policy_name": policy.name, "version": 1},
    )
    session.add(approval)

    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="RISK_POLICY_CREATED",
        resource_type="risk_policy",
        resource_id=str(policy.id),
        details={"name": policy.name, "approval_request_id": str(approval.id)},
    )
    await session.commit()
    return {
        "id": str(policy.id),
        "name": policy.name,
        "status": policy.status,
        "version_id": str(ver.id),
        "approval_request_id": str(approval.id),
    }


@router.post("/risk-policies/{policy_id}/activate")
async def activate_risk_policy(
    policy_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.RISK_POLICIES_CONFIGURE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    policy = (
        await session.execute(
            select(RiskPolicyModel).where(
                RiskPolicyModel.id == policy_id,
                RiskPolicyModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if policy is None:
        raise NotFoundError("Risk policy not found in active organization.")

    # Maker-checker enforcement: author cannot self-activate their own policy
    if not check_maker_checker_distinct(policy.created_by, principal.actor_id):
        raise MakerCheckerViolationError(
            "Maker-checker policy violation: the user who proposed a risk policy cannot activate it."
        )

    latest_ver = (
        await session.execute(
            select(RiskPolicyVersionModel)
            .where(RiskPolicyVersionModel.policy_id == policy.id)
            .order_by(desc(RiskPolicyVersionModel.version))
            .limit(1)
        )
    ).scalar_one_or_none()
    if latest_ver is None:
        raise NotFoundError("No version available for this policy.")

    # Deactivate prior active policies in this organization
    prior_active = (
        await session.execute(
            select(RiskPolicyModel).where(
                RiskPolicyModel.organization_id == principal.organization_id,
                RiskPolicyModel.status == "ACTIVE",
                RiskPolicyModel.id != policy.id,
            )
        )
    ).scalars().all()
    for p in prior_active:
        p.status = "ARCHIVED"

    now = datetime.now(UTC).replace(tzinfo=None)
    latest_ver.status = "ACTIVE"
    latest_ver.approved_by = principal.actor_id
    latest_ver.activated_at = now
    policy.status = "ACTIVE"
    policy.active_version_id = latest_ver.id

    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="RISK_POLICY_ACTIVATED",
        resource_type="risk_policy",
        resource_id=str(policy.id),
        details={"version": latest_ver.version},
    )
    await session.commit()
    return {
        "id": str(policy.id),
        "status": policy.status,
        "active_version": latest_ver.version,
        "activated_at": now.isoformat(),
    }


@router.post("/risk-policies/simulate-preview")
async def simulate_risk_preview(
    body: SimulateRiskPreviewRequest,
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> dict[str, Any]:
    """Hypothetical sandbox risk scoring simulator (never writes to database)."""
    try:
        cfg = RiskPolicyConfig(
            ml_weight=Decimal(str(body.ml_weight)),
            rules_weight=Decimal(str(body.rules_weight)),
            anomaly_weight=Decimal(str(body.anomaly_weight)),
        )
        res = compute_hybrid_risk(
            fraud_probability=body.ml_score / 100.0,
            rules_score=Decimal(str(body.rules_score)),
            anomaly_score=body.anomaly_score,
            matched_rule_codes=["SIMULATED_RULE_SIGNAL"] if body.rules_score > 0 else [],
            mandatory_override=body.mandatory_override,
            policy=cfg,
            ml_available=True,
        )
    except ValueError as exc:
        raise ValidationDomainError(str(exc)) from exc

    return {
        "hypothetical_simulation": True,
        "risk_score": float(res.risk_score),
        "risk_level": res.risk_level.value,
        "recommendation": res.recommendation.value,
        "scoring_mode": res.scoring_mode,
        "override_applied": res.override_applied,
        "reason_codes": res.reason_codes,
    }


@router.get("/approvals")
async def list_approvals(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(ApprovalRequestModel)
            .where(ApprovalRequestModel.organization_id == principal.organization_id)
            .order_by(desc(ApprovalRequestModel.created_at))
            .limit(100)
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": str(r.id),
                "resource_type": r.resource_type,
                "resource_id": str(r.resource_id),
                "action": r.action,
                "status": r.status,
                "requested_by": str(r.requested_by),
                "approved_by": str(r.approved_by) if r.approved_by else None,
                "decision_notes": r.decision_notes,
                "payload": r.payload_json,
                "created_at": r.created_at.isoformat(),
                "decided_at": r.decided_at.isoformat() if r.decided_at else None,
            }
            for r in rows
        ]
    }


@router.post("/approvals/{approval_id}/approve")
async def approve_request(
    approval_id: uuid.UUID,
    body: ApprovalDecisionRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.RISK_POLICIES_CONFIGURE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    req = (
        await session.execute(
            select(ApprovalRequestModel).where(
                ApprovalRequestModel.id == approval_id,
                ApprovalRequestModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if req is None:
        raise NotFoundError("Approval request not found.")
    if req.status != "PENDING":
        raise ConflictError(f"Approval request is already {req.status}.")
    if not check_maker_checker_distinct(req.requested_by, principal.actor_id):
        raise MakerCheckerViolationError("Requester cannot approve their own sensitive request.")

    now = datetime.now(UTC).replace(tzinfo=None)
    req.status = "APPROVED"
    req.approved_by = principal.actor_id
    req.decision_notes = body.notes
    req.decided_at = now
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="APPROVAL_GRANTED",
        resource_type=req.resource_type,
        resource_id=str(req.resource_id),
        details={"approval_id": str(req.id), "action": req.action},
    )
    await session.commit()
    return {"id": str(req.id), "status": req.status, "approved_by": str(principal.actor_id)}


@router.post("/approvals/{approval_id}/reject")
async def reject_request(
    approval_id: uuid.UUID,
    body: ApprovalDecisionRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.RISK_POLICIES_CONFIGURE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    req = (
        await session.execute(
            select(ApprovalRequestModel).where(
                ApprovalRequestModel.id == approval_id,
                ApprovalRequestModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if req is None:
        raise NotFoundError("Approval request not found.")
    if req.status != "PENDING":
        raise ConflictError(f"Approval request is already {req.status}.")
    if not check_maker_checker_distinct(req.requested_by, principal.actor_id):
        raise MakerCheckerViolationError("Requester cannot decide their own sensitive request.")

    now = datetime.now(UTC).replace(tzinfo=None)
    req.status = "REJECTED"
    req.approved_by = principal.actor_id
    req.decision_notes = body.notes
    req.decided_at = now
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="APPROVAL_REJECTED",
        resource_type=req.resource_type,
        resource_id=str(req.resource_id),
        details={"approval_id": str(req.id), "notes": body.notes},
    )
    await session.commit()
    return {"id": str(req.id), "status": req.status}
