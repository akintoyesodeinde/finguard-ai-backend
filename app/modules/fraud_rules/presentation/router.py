"""Configurable deterministic fraud rules CRUD, sandbox testing, versioning & publishing API."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_permission
from app.core.database import get_db_session
from app.core.exceptions import ConflictError, NotFoundError, ValidationDomainError
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.persistence.redis_cache import get_redis_cache
from app.modules.audit.application.service import record_audit_event
from app.modules.fraud_rules.domain.engine import (
    ALLOWED_FIELDS,
    ALLOWED_OPERATORS,
    RuleValidationError,
    evaluate_condition_tree,
    validate_condition_tree,
)
from app.modules.fraud_rules.infrastructure.models import (
    FraudRuleModel,
    FraudRuleVersionModel,
)
from app.modules.identity.domain.rbac import AuthenticatedPrincipal, PermissionCode

router = APIRouter(tags=["Fraud Rules Engine"])


class CreateFraudRuleRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Z0-9_]+$")
    name: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=1000)
    category: str = Field(default="BEHAVIORAL", max_length=64)
    conditions_json: dict[str, Any]
    weight: Decimal = Field(ge=Decimal("0.00"), le=Decimal("100.00"), default=Decimal("15.00"))
    priority: int = Field(ge=1, le=1000, default=100)
    is_mandatory_override: bool = False
    override_recommendation: str | None = Field(default=None, max_length=32)


class UpdateFraudRuleRequest(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    conditions_json: dict[str, Any]
    weight: Decimal = Field(ge=Decimal("0.00"), le=Decimal("100.00"))
    priority: int = Field(ge=1, le=1000, default=100)
    is_mandatory_override: bool = False
    override_recommendation: str | None = None


class TestFraudRuleRequest(BaseModel):
    sample_context: dict[str, Any]


@router.get("/fraud-rules/schema")
async def get_rule_builder_schema(
    _principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FRAUD_RULES_READ)),
) -> dict[str, Any]:
    return {
        "allowed_fields": sorted(ALLOWED_FIELDS),
        "allowed_operators": sorted(ALLOWED_OPERATORS),
        "combinators": ["all", "any", "not"],
    }


@router.get("/fraud-rules")
async def list_fraud_rules(
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FRAUD_RULES_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rules = (
        await session.execute(
            select(FraudRuleModel)
            .where(FraudRuleModel.organization_id == principal.organization_id)
            .order_by(FraudRuleModel.created_at.desc())
        )
    ).scalars().all()

    items = []
    for r in rules:
        versions = (
            await session.execute(
                select(FraudRuleVersionModel)
                .where(FraudRuleVersionModel.rule_id == r.id)
                .order_by(desc(FraudRuleVersionModel.version))
            )
        ).scalars().all()
        latest = versions[0] if versions else None
        active = next((v for v in versions if v.id == r.active_version_id), latest)
        items.append(
            {
                "id": str(r.id),
                "code": r.code,
                "name": r.name,
                "description": r.description,
                "category": r.category,
                "status": r.status,
                "active_version": active.version if active else 0,
                "latest_version": latest.version if latest else 0,
                "weight": float(active.weight) if active else 0.0,
                "priority": active.priority if active else 100,
                "is_mandatory_override": active.is_mandatory_override if active else False,
                "override_recommendation": active.override_recommendation if active else None,
                "conditions_json": active.conditions_json if active else {},
                "updated_at": r.updated_at.isoformat(),
            }
        )
    return {"items": items, "total": len(items)}


@router.post("/fraud-rules", status_code=status.HTTP_201_CREATED)
async def create_fraud_rule(
    body: CreateFraudRuleRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.FRAUD_RULES_CONFIGURE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        validate_condition_tree(body.conditions_json)
    except RuleValidationError as exc:
        raise ValidationDomainError(str(exc)) from exc

    existing = (
        await session.execute(
            select(FraudRuleModel).where(
                FraudRuleModel.organization_id == principal.organization_id,
                FraudRuleModel.code == body.code,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Fraud rule code '{body.code}' already exists in this organization.")

    rule = FraudRuleModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        code=body.code,
        name=body.name,
        description=body.description,
        category=body.category,
        status="DRAFT",
        created_by=principal.actor_id,
    )
    session.add(rule)
    await session.flush()

    ver = FraudRuleVersionModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        rule_id=rule.id,
        version=1,
        conditions_json=body.conditions_json,
        weight=body.weight,
        priority=body.priority,
        is_mandatory_override=body.is_mandatory_override,
        override_recommendation=body.override_recommendation,
        status="DRAFT",
        created_by=principal.actor_id,
    )
    session.add(ver)
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="FRAUD_RULE_CREATED",
        resource_type="fraud_rule",
        resource_id=str(rule.id),
        details={"code": rule.code, "version": 1},
    )
    await session.commit()
    return {
        "id": str(rule.id),
        "code": rule.code,
        "name": rule.name,
        "status": rule.status,
        "version_id": str(ver.id),
        "version": ver.version,
    }


@router.put("/fraud-rules/{rule_id}")
async def update_fraud_rule(
    rule_id: uuid.UUID,
    body: UpdateFraudRuleRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.FRAUD_RULES_CONFIGURE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        validate_condition_tree(body.conditions_json)
    except RuleValidationError as exc:
        raise ValidationDomainError(str(exc)) from exc

    rule = (
        await session.execute(
            select(FraudRuleModel).where(
                FraudRuleModel.id == rule_id,
                FraudRuleModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if rule is None:
        raise NotFoundError("Fraud rule not found in active organization.")

    if body.name:
        rule.name = body.name
    if body.description is not None:
        rule.description = body.description

    max_v = (
        await session.execute(
            select(func.coalesce(func.max(FraudRuleVersionModel.version), 0)).where(
                FraudRuleVersionModel.rule_id == rule.id
            )
        )
    ).scalar_one()
    next_ver = int(max_v) + 1

    ver = FraudRuleVersionModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        rule_id=rule.id,
        version=next_ver,
        conditions_json=body.conditions_json,
        weight=body.weight,
        priority=body.priority,
        is_mandatory_override=body.is_mandatory_override,
        override_recommendation=body.override_recommendation,
        status="DRAFT",
        created_by=principal.actor_id,
    )
    session.add(ver)
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="FRAUD_RULE_VERSION_CREATED",
        resource_type="fraud_rule",
        resource_id=str(rule.id),
        details={"code": rule.code, "version": next_ver},
    )
    await session.commit()
    return {
        "id": str(rule.id),
        "code": rule.code,
        "version_id": str(ver.id),
        "version": next_ver,
        "status": "DRAFT",
    }


@router.post("/fraud-rules/{rule_id}/test")
async def test_fraud_rule(
    rule_id: uuid.UUID,
    body: TestFraudRuleRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.FRAUD_RULES_CONFIGURE)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rule = (
        await session.execute(
            select(FraudRuleModel).where(
                FraudRuleModel.id == rule_id,
                FraudRuleModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if rule is None:
        raise NotFoundError("Fraud rule not found in active organization.")

    latest_ver = (
        await session.execute(
            select(FraudRuleVersionModel)
            .where(FraudRuleVersionModel.rule_id == rule.id)
            .order_by(desc(FraudRuleVersionModel.version))
            .limit(1)
        )
    ).scalar_one_or_none()
    if latest_ver is None:
        raise NotFoundError("No rule version exists.")

    matched = evaluate_condition_tree(latest_ver.conditions_json, body.sample_context)
    return {
        "rule_id": str(rule.id),
        "rule_code": rule.code,
        "version": latest_ver.version,
        "matched": matched,
        "contribution": float(latest_ver.weight) if matched else 0.0,
        "is_mandatory_override": bool(latest_ver.is_mandatory_override and matched),
        "override_recommendation": latest_ver.override_recommendation if matched else None,
    }


@router.post("/fraud-rules/{rule_id}/publish")
async def publish_fraud_rule(
    rule_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.FRAUD_RULES_CONFIGURE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rule = (
        await session.execute(
            select(FraudRuleModel).where(
                FraudRuleModel.id == rule_id,
                FraudRuleModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if rule is None:
        raise NotFoundError("Fraud rule not found in active organization.")

    latest_ver = (
        await session.execute(
            select(FraudRuleVersionModel)
            .where(FraudRuleVersionModel.rule_id == rule.id)
            .order_by(desc(FraudRuleVersionModel.version))
            .limit(1)
        )
    ).scalar_one_or_none()
    if latest_ver is None:
        raise NotFoundError("No version available to publish.")

    now = datetime.now(UTC).replace(tzinfo=None)
    latest_ver.status = "ACTIVE"
    latest_ver.approved_by = principal.actor_id
    latest_ver.published_at = now
    rule.status = "ACTIVE"
    rule.active_version_id = latest_ver.id

    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="FRAUD_RULE_PUBLISHED",
        resource_type="fraud_rule",
        resource_id=str(rule.id),
        details={"code": rule.code, "version": latest_ver.version},
    )
    await session.commit()
    await get_redis_cache().invalidate_category(principal.organization_id, "active_rules")
    return {
        "id": str(rule.id),
        "code": rule.code,
        "status": rule.status,
        "active_version": latest_ver.version,
        "published_at": now.isoformat(),
    }
