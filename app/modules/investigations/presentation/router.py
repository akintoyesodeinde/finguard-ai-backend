"""Investigation case lifecycle, evidence integrity, comments, escalation & fraud label verification."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_permission
from app.core.database import get_db_session
from app.core.exceptions import (
    ForbiddenError,
    InvalidStateTransitionError,
    MakerCheckerViolationError,
    NotFoundError,
    ValidationDomainError,
)
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.messaging.events import DomainEventType
from app.infrastructure.messaging.outbox import enqueue_outbox_event
from app.infrastructure.storage.object_storage import get_object_storage
from app.modules.alerts.infrastructure.models import FraudAlertModel
from app.modules.audit.application.service import record_audit_event
from app.modules.identity.domain.rbac import (
    AuthenticatedPrincipal,
    PermissionCode,
    check_maker_checker_distinct,
)
from app.modules.identity.infrastructure.models import UserModel
from app.modules.investigations.infrastructure.models import (
    CaseAlertModel,
    CaseCommentModel,
    CaseEvidenceModel,
    CaseStatusHistoryModel,
    FraudLabelModel,
    InvestigationCaseModel,
)

router = APIRouter(tags=["Fraud Investigations"])

LEGAL_CASE_TRANSITIONS: dict[str, set[str]] = {
    "OPEN": {"ASSIGNED", "INVESTIGATING", "ESCALATED", "DISMISSED"},
    "ASSIGNED": {"INVESTIGATING", "PENDING_REVIEW", "ESCALATED", "CONFIRMED", "DISMISSED"},
    "INVESTIGATING": {"PENDING_REVIEW", "ESCALATED", "CONFIRMED", "DISMISSED"},
    "PENDING_REVIEW": {"INVESTIGATING", "ESCALATED", "CONFIRMED", "DISMISSED"},
    "ESCALATED": {"INVESTIGATING", "PENDING_REVIEW", "CONFIRMED", "DISMISSED"},
    "CONFIRMED": set(),
    "DISMISSED": set(),
}

ALLOWED_EVIDENCE_TYPES = {
    "text/plain",
    "text/csv",
    "application/pdf",
    "application/json",
    "image/png",
    "image/jpeg",
}


class CreateCaseRequest(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str = Field(default="", max_length=4000)
    priority: str = Field(default="HIGH", pattern=r"^(LOW|MEDIUM|HIGH|CRITICAL)$")
    alert_ids: list[uuid.UUID] = Field(default_factory=list)
    assigned_to: uuid.UUID | None = None


class AssignCaseRequest(BaseModel):
    assigned_to: uuid.UUID
    notes: str | None = None


class AddCommentRequest(BaseModel):
    comment: str = Field(min_length=1, max_length=4000)
    is_internal: bool = True


class ResolveCaseRequest(BaseModel):
    outcome: str = Field(pattern=r"^(CONFIRMED|DISMISSED)$")
    notes: str = Field(min_length=3, max_length=4000)
    submit_fraud_label: bool = True


class EscalateCaseRequest(BaseModel):
    notes: str = Field(min_length=3, max_length=2000)


class VerifyLabelRequest(BaseModel):
    verification_status: str = Field(pattern=r"^(VERIFIED|REJECTED)$")
    notes: str | None = None


def _transition_case(
    session: AsyncSession,
    *,
    case: InvestigationCaseModel,
    new_status: str,
    actor_id: uuid.UUID,
    notes: str | None = None,
) -> None:
    prev = case.status
    if new_status != prev and new_status not in LEGAL_CASE_TRANSITIONS.get(prev, set()):
        raise InvalidStateTransitionError(
            f"Illegal investigation case status transition: {prev} -> {new_status}"
        )
    case.status = new_status
    session.add(
        CaseStatusHistoryModel(
            id=generate_uuid7(),
            organization_id=case.organization_id,
            case_id=case.id,
            previous_status=prev,
            new_status=new_status,
            notes=notes,
            changed_by=actor_id,
        )
    )


@router.post("/cases", status_code=status.HTTP_201_CREATED)
async def create_case(
    body: CreateCaseRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.CASES_INVESTIGATE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    case_id = generate_uuid7()
    short_num = str(case_id).split("-")[0].upper()
    case_number = f"CASE-{datetime.now(UTC).strftime('%Y%m')}-{short_num}"
    initial_status = "ASSIGNED" if body.assigned_to else "OPEN"

    now = datetime.now(UTC).replace(tzinfo=None)
    case = InvestigationCaseModel(
        id=case_id,
        organization_id=principal.organization_id,
        case_number=case_number,
        title=body.title,
        description=body.description,
        assigned_to=body.assigned_to,
        priority=body.priority,
        status=initial_status,
        created_by=principal.actor_id,
        created_at=now,
        updated_at=now,
    )
    session.add(case)
    await session.flush()

    session.add(
        CaseStatusHistoryModel(
            id=generate_uuid7(),
            organization_id=principal.organization_id,
            case_id=case.id,
            previous_status=None,
            new_status=initial_status,
            notes="Investigation case opened",
            changed_by=principal.actor_id,
        )
    )

    linked_alerts = 0
    for aid in body.alert_ids:
        alert = (
            await session.execute(
                select(FraudAlertModel).where(
                    FraudAlertModel.id == aid,
                    FraudAlertModel.organization_id == principal.organization_id,
                )
            )
        ).scalar_one_or_none()
        if alert is not None:
            session.add(
                CaseAlertModel(
                    case_id=case.id,
                    alert_id=alert.id,
                    organization_id=principal.organization_id,
                )
            )
            alert.status = "IN_INVESTIGATION"
            linked_alerts += 1

    await enqueue_outbox_event(
        session,
        organization_id=principal.organization_id,
        aggregate_type="investigation_case",
        aggregate_id=case.id,
        event_type=DomainEventType.INVESTIGATION_CASE_OPENED,
        payload={
            "case_id": str(case.id),
            "case_number": case.case_number,
            "priority": case.priority,
            "linked_alerts": linked_alerts,
        },
    )
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="INVESTIGATION_CASE_CREATED",
        resource_type="investigation_case",
        resource_id=str(case.id),
        details={"case_number": case.case_number, "priority": case.priority},
    )
    await session.commit()
    return {
        "id": str(case.id),
        "case_number": case.case_number,
        "title": case.title,
        "priority": case.priority,
        "status": case.status,
        "linked_alerts": linked_alerts,
        "created_at": case.created_at.isoformat(),
    }


@router.get("/cases")
async def list_cases(
    status_filter: str | None = Query(default=None, alias="status"),
    priority: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.CASES_INVESTIGATE)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    stmt = select(InvestigationCaseModel).where(
        InvestigationCaseModel.organization_id == principal.organization_id
    )
    if status_filter:
        stmt = stmt.where(InvestigationCaseModel.status == status_filter.upper())
    if priority:
        stmt = stmt.where(InvestigationCaseModel.priority == priority.upper())

    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await session.execute(
            stmt.order_by(desc(InvestigationCaseModel.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    return {
        "items": [
            {
                "id": str(c.id),
                "case_number": c.case_number,
                "title": c.title,
                "priority": c.priority,
                "status": c.status,
                "assigned_to": str(c.assigned_to) if c.assigned_to else None,
                "resolution_outcome": c.resolution_outcome,
                "created_at": c.created_at.isoformat(),
                "resolved_at": c.resolved_at.isoformat() if c.resolved_at else None,
            }
            for c in rows
        ],
        "total": int(total),
        "page": page,
        "page_size": page_size,
    }


@router.get("/cases/{case_id}")
async def get_case_detail(
    case_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.CASES_INVESTIGATE)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    case = (
        await session.execute(
            select(InvestigationCaseModel).where(
                InvestigationCaseModel.id == case_id,
                InvestigationCaseModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Investigation case not found in active organization.")

    alerts = (
        await session.execute(
            select(FraudAlertModel)
            .join(CaseAlertModel, CaseAlertModel.alert_id == FraudAlertModel.id)
            .where(
                CaseAlertModel.case_id == case.id,
                CaseAlertModel.organization_id == principal.organization_id,
            )
        )
    ).scalars().all()

    comments = (
        await session.execute(
            select(CaseCommentModel, UserModel.full_name, UserModel.email)
            .join(UserModel, UserModel.id == CaseCommentModel.author_id)
            .where(
                CaseCommentModel.case_id == case.id,
                CaseCommentModel.organization_id == principal.organization_id,
            )
            .order_by(CaseCommentModel.created_at.asc())
        )
    ).all()

    evidence = (
        await session.execute(
            select(CaseEvidenceModel)
            .where(
                CaseEvidenceModel.case_id == case.id,
                CaseEvidenceModel.organization_id == principal.organization_id,
            )
            .order_by(CaseEvidenceModel.uploaded_at.desc())
        )
    ).scalars().all()

    history = (
        await session.execute(
            select(CaseStatusHistoryModel)
            .where(
                CaseStatusHistoryModel.case_id == case.id,
                CaseStatusHistoryModel.organization_id == principal.organization_id,
            )
            .order_by(CaseStatusHistoryModel.changed_at.asc())
        )
    ).scalars().all()

    labels = (
        await session.execute(
            select(FraudLabelModel).where(
                FraudLabelModel.case_id == case.id,
                FraudLabelModel.organization_id == principal.organization_id,
            )
        )
    ).scalars().all()

    return {
        "id": str(case.id),
        "case_number": case.case_number,
        "title": case.title,
        "description": case.description,
        "priority": case.priority,
        "status": case.status,
        "assigned_to": str(case.assigned_to) if case.assigned_to else None,
        "resolution_outcome": case.resolution_outcome,
        "resolution_notes": case.resolution_notes,
        "created_at": case.created_at.isoformat(),
        "resolved_at": case.resolved_at.isoformat() if case.resolved_at else None,
        "alerts": [
            {
                "id": str(a.id),
                "transaction_id": str(a.transaction_id),
                "severity": a.severity,
                "status": a.status,
                "title": a.title,
            }
            for a in alerts
        ],
        "comments": [
            {
                "id": str(cm.id),
                "author_name": name,
                "author_email": email,
                "comment": cm.comment,
                "is_internal": cm.is_internal,
                "created_at": cm.created_at.isoformat(),
            }
            for cm, name, email in comments
        ],
        "evidence": [
            {
                "id": str(ev.id),
                "file_name": ev.file_name,
                "content_type": ev.content_type,
                "size_bytes": ev.size_bytes,
                "checksum": ev.checksum,
                "uploaded_at": ev.uploaded_at.isoformat(),
            }
            for ev in evidence
        ],
        "status_history": [
            {
                "previous_status": h.previous_status,
                "new_status": h.new_status,
                "notes": h.notes,
                "changed_at": h.changed_at.isoformat(),
            }
            for h in history
        ],
        "fraud_labels": [
            {
                "id": str(lb.id),
                "transaction_id": str(lb.transaction_id),
                "label": lb.label,
                "verification_status": lb.verification_status,
                "submitted_by": str(lb.submitted_by),
                "verified_by": str(lb.verified_by) if lb.verified_by else None,
            }
            for lb in labels
        ],
    }


@router.post("/cases/{case_id}/assign")
async def assign_case(
    case_id: uuid.UUID,
    body: AssignCaseRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.CASES_INVESTIGATE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    case = (
        await session.execute(
            select(InvestigationCaseModel).where(
                InvestigationCaseModel.id == case_id,
                InvestigationCaseModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Investigation case not found.")

    case.assigned_to = body.assigned_to
    next_status = "INVESTIGATING" if case.status == "ASSIGNED" else "ASSIGNED"
    if case.status in {"OPEN", "ASSIGNED"}:
        _transition_case(
            session,
            case=case,
            new_status=next_status,
            actor_id=principal.actor_id,
            notes=body.notes or f"Assigned to investigator {body.assigned_to}",
        )
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="INVESTIGATION_CASE_ASSIGNED",
        resource_type="investigation_case",
        resource_id=str(case.id),
        details={"assigned_to": str(body.assigned_to)},
    )
    await session.commit()
    return {"id": str(case.id), "status": case.status, "assigned_to": str(body.assigned_to)}


@router.post("/cases/{case_id}/comments", status_code=status.HTTP_201_CREATED)
async def add_case_comment(
    case_id: uuid.UUID,
    body: AddCommentRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.CASES_INVESTIGATE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    case = (
        await session.execute(
            select(InvestigationCaseModel).where(
                InvestigationCaseModel.id == case_id,
                InvestigationCaseModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Investigation case not found.")

    if case.status in {"OPEN", "ASSIGNED"}:
        _transition_case(
            session,
            case=case,
            new_status="INVESTIGATING",
            actor_id=principal.actor_id,
            notes="Investigation commentary added",
        )

    comment = CaseCommentModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        case_id=case.id,
        author_id=principal.actor_id,
        comment=body.comment,
        is_internal=body.is_internal,
    )
    session.add(comment)
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="INVESTIGATION_COMMENT_ADDED",
        resource_type="investigation_case",
        resource_id=str(case.id),
    )
    await session.commit()
    return {"id": str(comment.id), "case_id": str(case.id), "comment": comment.comment}


@router.post("/cases/{case_id}/evidence", status_code=status.HTTP_201_CREATED)
async def upload_case_evidence(
    case_id: uuid.UUID,
    file: UploadFile = File(...),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.CASES_INVESTIGATE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    case = (
        await session.execute(
            select(InvestigationCaseModel).where(
                InvestigationCaseModel.id == case_id,
                InvestigationCaseModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Investigation case not found.")

    content_type = file.content_type or "application/octet-stream"
    if content_type not in ALLOWED_EVIDENCE_TYPES:
        raise ValidationDomainError(
            f"Unsupported evidence MIME type '{content_type}'. Allowed: {sorted(ALLOWED_EVIDENCE_TYPES)}"
        )

    data = await file.read()
    if len(data) == 0 or len(data) > 10 * 1024 * 1024:
        raise ValidationDomainError("Evidence file must be between 1 byte and 10 MB.")

    storage = get_object_storage()
    object_key, checksum = storage.put_tenant_object(
        organization_id=principal.organization_id,
        category=f"evidence/{case.id}",
        filename=file.filename or "evidence.bin",
        content=data,
        content_type=content_type,
    )

    ev = CaseEvidenceModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        case_id=case.id,
        file_name=file.filename or "evidence.bin",
        content_type=content_type,
        size_bytes=len(data),
        object_key=object_key,
        checksum=checksum,
        uploaded_by=principal.actor_id,
    )
    session.add(ev)
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="INVESTIGATION_EVIDENCE_UPLOADED",
        resource_type="case_evidence",
        resource_id=str(ev.id),
        details={"case_id": str(case.id), "file_name": ev.file_name, "checksum": checksum},
    )
    await session.commit()
    return {
        "id": str(ev.id),
        "file_name": ev.file_name,
        "size_bytes": ev.size_bytes,
        "checksum": ev.checksum,
        "object_key": ev.object_key,
    }


@router.get("/cases/{case_id}/evidence/{evidence_id}/download")
async def download_case_evidence(
    case_id: uuid.UUID,
    evidence_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.CASES_INVESTIGATE)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    ev = (
        await session.execute(
            select(CaseEvidenceModel).where(
                CaseEvidenceModel.id == evidence_id,
                CaseEvidenceModel.case_id == case_id,
                CaseEvidenceModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if ev is None:
        raise NotFoundError("Case evidence not found in active organization.")

    data = get_object_storage().get_tenant_object(
        organization_id=principal.organization_id,
        object_key=ev.object_key,
        expected_checksum=ev.checksum,
    )
    return Response(
        content=data,
        media_type=ev.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{ev.file_name}"',
            "X-Content-SHA256": ev.checksum,
        },
    )


@router.post("/cases/{case_id}/escalate")
async def escalate_case(
    case_id: uuid.UUID,
    body: EscalateCaseRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.CASES_INVESTIGATE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    case = (
        await session.execute(
            select(InvestigationCaseModel).where(
                InvestigationCaseModel.id == case_id,
                InvestigationCaseModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Investigation case not found.")

    _transition_case(
        session,
        case=case,
        new_status="ESCALATED",
        actor_id=principal.actor_id,
        notes=body.notes,
    )
    case.priority = "CRITICAL"
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="INVESTIGATION_CASE_ESCALATED",
        resource_type="investigation_case",
        resource_id=str(case.id),
        details={"notes": body.notes},
    )
    await session.commit()
    return {"id": str(case.id), "status": case.status, "priority": case.priority}


@router.post("/cases/{case_id}/resolve")
async def resolve_case(
    case_id: uuid.UUID,
    body: ResolveCaseRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.CASES_RESOLVE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    case = (
        await session.execute(
            select(InvestigationCaseModel).where(
                InvestigationCaseModel.id == case_id,
                InvestigationCaseModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Investigation case not found.")

    # Enforce limited permission scope for Fraud Analysts on CRITICAL / unassigned cases
    scope = principal.get_permission_scope(PermissionCode.CASES_RESOLVE)
    if scope == "ASSIGNED_LOW_MEDIUM_ONLY":
        if case.priority in {"HIGH", "CRITICAL"}:
            _transition_case(
                session,
                case=case,
                new_status="PENDING_REVIEW",
                actor_id=principal.actor_id,
                notes=f"High-impact resolution ({body.outcome}) submitted for supervisor approval: {body.notes}",
            )
            case.resolution_outcome = body.outcome
            case.resolution_notes = body.notes
            case.resolved_by = principal.actor_id
            await record_audit_event(
                session,
                organization_id=principal.organization_id,
                actor_id=principal.actor_id,
                action="INVESTIGATION_CASE_SUBMITTED_FOR_APPROVAL",
                resource_type="investigation_case",
                resource_id=str(case.id),
                details={"proposed_outcome": body.outcome},
            )
            await session.commit()
            return {
                "id": str(case.id),
                "status": case.status,
                "message": "High-impact case moved to PENDING_REVIEW for Risk Manager/Compliance approval.",
            }
        if case.assigned_to and case.assigned_to != principal.actor_id:
            raise ForbiddenError("Fraud Analysts may only resolve cases assigned to them.")

    # If resolving a PENDING_REVIEW case, enforce maker-checker distinctness
    if case.status == "PENDING_REVIEW" and not check_maker_checker_distinct(
        case.resolved_by, principal.actor_id
    ):
        raise MakerCheckerViolationError(
            "Maker-checker violation: the analyst who submitted resolution cannot approve it."
        )

    now = datetime.now(UTC).replace(tzinfo=None)
    _transition_case(
        session,
        case=case,
        new_status=body.outcome,
        actor_id=principal.actor_id,
        notes=body.notes,
    )
    case.resolution_outcome = body.outcome
    case.resolution_notes = body.notes
    if case.resolved_by is None:
        case.resolved_by = principal.actor_id
    else:
        case.approved_by = principal.actor_id
    case.resolved_at = now

    # Close linked alerts & optionally stage fraud label (PENDING_VERIFICATION until independently verified)
    linked_alerts = (
        await session.execute(
            select(FraudAlertModel)
            .join(CaseAlertModel, CaseAlertModel.alert_id == FraudAlertModel.id)
            .where(CaseAlertModel.case_id == case.id)
        )
    ).scalars().all()
    label_ids: list[str] = []
    for alert in linked_alerts:
        alert.status = "RESOLVED"
        if body.submit_fraud_label:
            lbl = FraudLabelModel(
                id=generate_uuid7(),
                organization_id=principal.organization_id,
                transaction_id=alert.transaction_id,
                case_id=case.id,
                label="FRAUD" if body.outcome == "CONFIRMED" else "LEGITIMATE",
                source="INVESTIGATION",
                verification_status="PENDING_VERIFICATION",
                submitted_by=principal.actor_id,
                notes=body.notes,
            )
            session.add(lbl)
            label_ids.append(str(lbl.id))

    await enqueue_outbox_event(
        session,
        organization_id=principal.organization_id,
        aggregate_type="investigation_case",
        aggregate_id=case.id,
        event_type=DomainEventType.INVESTIGATION_CASE_RESOLVED,
        payload={
            "case_id": str(case.id),
            "outcome": body.outcome,
            "staged_labels": len(label_ids),
        },
    )
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="INVESTIGATION_CASE_RESOLVED",
        resource_type="investigation_case",
        resource_id=str(case.id),
        details={"outcome": body.outcome, "label_ids": label_ids},
    )
    await session.commit()
    return {
        "id": str(case.id),
        "status": case.status,
        "resolution_outcome": case.resolution_outcome,
        "staged_fraud_label_ids": label_ids,
        "resolved_at": now.isoformat(),
    }


@router.post("/fraud-labels/{label_id}/verify")
async def verify_fraud_label(
    label_id: uuid.UUID,
    body: VerifyLabelRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.CASES_RESOLVE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Independent second-person verification before a label may enter ML training datasets."""
    lbl = (
        await session.execute(
            select(FraudLabelModel).where(
                FraudLabelModel.id == label_id,
                FraudLabelModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if lbl is None:
        raise NotFoundError("Fraud label not found in active organization.")
    if not check_maker_checker_distinct(lbl.submitted_by, principal.actor_id):
        raise MakerCheckerViolationError(
            "Fraud label submitter cannot independently verify their own label for ML training."
        )

    now = datetime.now(UTC).replace(tzinfo=None)
    lbl.verification_status = body.verification_status
    lbl.verified_by = principal.actor_id
    lbl.verified_at = now
    if body.notes:
        lbl.notes = body.notes

    if body.verification_status == "VERIFIED":
        await enqueue_outbox_event(
            session,
            organization_id=principal.organization_id,
            aggregate_type="fraud_label",
            aggregate_id=lbl.id,
            event_type=DomainEventType.FRAUD_LABEL_VERIFIED,
            payload={"label_id": str(lbl.id), "transaction_id": str(lbl.transaction_id), "label": lbl.label},
        )
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="FRAUD_LABEL_VERIFIED",
        resource_type="fraud_label",
        resource_id=str(lbl.id),
        details={"verification_status": body.verification_status},
    )
    await session.commit()
    return {"id": str(lbl.id), "verification_status": lbl.verification_status}
