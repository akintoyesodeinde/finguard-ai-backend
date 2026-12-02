"""CSV and PDF operational report generation, status polling & authorized downloads."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, Field
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_permission
from app.core.database import get_db_session
from app.core.exceptions import ForbiddenError, NotFoundError
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.messaging.events import DomainEventType
from app.infrastructure.messaging.outbox import enqueue_outbox_event
from app.infrastructure.storage.object_storage import get_object_storage
from app.modules.audit.application.service import record_audit_event
from app.modules.identity.domain.rbac import AuthenticatedPrincipal, PermissionCode
from app.modules.reporting.infrastructure.models import ReportJobModel
from app.modules.risk_scoring.infrastructure.models import RiskAssessmentModel
from app.modules.transactions.infrastructure.models import TransactionModel

router = APIRouter(tags=["Reporting & Exports"])


class CreateReportRequest(BaseModel):
    report_type: str = Field(
        default="FRAUD_SUMMARY",
        pattern=r"^(FRAUD_SUMMARY|FLAGGED_TRANSACTIONS|INVESTIGATION_WORKLOAD|AUDIT_COMPLIANCE|ML_EVALUATION)$",
    )
    output_format: str = Field(default="CSV", pattern=r"^(CSV|PDF)$")
    days: int = Field(default=30, ge=1, le=365)


def _render_pdf_summary(title: str, lines: list[str]) -> bytes:
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=letter)
    pdf.setTitle(title)
    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawString(48, 745, "FinGuard AI — Financial Risk Intelligence Report (SANDBOX)")
    pdf.setFont("Helvetica", 10)
    pdf.drawString(48, 725, title)
    y = 695
    for line in lines[:42]:
        pdf.drawString(48, y, line[:105])
        y -= 15
        if y < 60:
            pdf.showPage()
            pdf.setFont("Helvetica", 10)
            y = 740
    pdf.save()
    return buf.getvalue()


@router.get("/reports")
async def list_reports(
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.REPORTS_EXPORT)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    scope = principal.get_permission_scope(PermissionCode.REPORTS_EXPORT)
    stmt = select(ReportJobModel).where(
        ReportJobModel.organization_id == principal.organization_id
    )
    if scope == "INVESTIGATION_OWN_ONLY":
        stmt = stmt.where(ReportJobModel.requested_by == principal.actor_id)
    rows = (
        await session.execute(stmt.order_by(desc(ReportJobModel.created_at)).limit(50))
    ).scalars().all()
    return {
        "items": [
            {
                "id": str(r.id),
                "report_type": r.report_type,
                "output_format": r.output_format,
                "status": r.status,
                "checksum": r.checksum,
                "created_at": r.created_at.isoformat(),
                "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            }
            for r in rows
        ]
    }


@router.post("/reports", status_code=status.HTTP_201_CREATED)
async def create_report(
    body: CreateReportRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.REPORTS_EXPORT, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    scope = principal.get_permission_scope(PermissionCode.REPORTS_EXPORT)
    if scope == "AUDIT_COMPLIANCE_ONLY" and body.report_type != "AUDIT_COMPLIANCE":
        raise ForbiddenError("Auditor role is limited to AUDIT_COMPLIANCE reports.")
    if scope == "ML_EVALUATION_ONLY" and body.report_type != "ML_EVALUATION":
        raise ForbiddenError("ML Engineer role is limited to ML_EVALUATION reports.")

    now = datetime.now(UTC).replace(tzinfo=None)
    since = now - timedelta(days=body.days)
    job = ReportJobModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        requested_by=principal.actor_id,
        report_type=body.report_type,
        output_format=body.output_format,
        parameters_json={"days": body.days},
        status="PROCESSING",
        expires_at=now + timedelta(days=7),
    )
    session.add(job)
    await session.flush()

    rows = (
        await session.execute(
            select(TransactionModel, RiskAssessmentModel)
            .outerjoin(RiskAssessmentModel, RiskAssessmentModel.transaction_id == TransactionModel.id)
            .where(
                TransactionModel.organization_id == principal.organization_id,
                TransactionModel.occurred_at >= since,
            )
            .order_by(desc(TransactionModel.occurred_at))
            .limit(1000)
        )
    ).all()

    if body.output_format == "CSV":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "transaction_id",
                "external_reference",
                "amount_minor",
                "currency",
                "status",
                "risk_score",
                "risk_level",
                "occurred_at",
            ]
        )
        for txn, ra in rows:
            writer.writerow(
                [
                    str(txn.id),
                    txn.external_reference,
                    txn.amount_minor,
                    txn.currency,
                    txn.status,
                    float(ra.risk_score) if ra else "",
                    ra.risk_level if ra else "",
                    txn.occurred_at.isoformat(),
                ]
            )
        content_bytes = buf.getvalue().encode("utf-8")
        content_type = "text/csv"
        ext = "csv"
    else:
        lines = [
            f"Report Type: {body.report_type} | Window: Last {body.days} days | Generated UTC: {now.isoformat()}",
            f"Organization ID: {principal.organization_id} | Rows Included: {len(rows)}",
            "-" * 85,
        ]
        for txn, ra in rows[:35]:
            lines.append(
                f"{txn.external_reference} | {txn.currency} {txn.amount_minor/100:,.2f} | "
                f"Score: {float(ra.risk_score) if ra else 0:.1f} ({ra.risk_level if ra else 'N/A'})"
            )
        content_bytes = _render_pdf_summary(f"{body.report_type} ({body.days}d)", lines)
        content_type = "application/pdf"
        ext = "pdf"

    object_key, checksum = get_object_storage().put_tenant_object(
        organization_id=principal.organization_id,
        category="reports",
        filename=f"{body.report_type.lower()}_{job.id}.{ext}",
        content=content_bytes,
        content_type=content_type,
    )
    job.object_key = object_key
    job.checksum = checksum
    job.status = "COMPLETED"
    job.completed_at = datetime.now(UTC).replace(tzinfo=None)

    await enqueue_outbox_event(
        session,
        organization_id=principal.organization_id,
        aggregate_type="report_job",
        aggregate_id=job.id,
        event_type=DomainEventType.REPORT_GENERATION_REQUESTED,
        payload={"report_id": str(job.id), "report_type": body.report_type, "format": body.output_format},
    )
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="REPORT_GENERATED",
        resource_type="report_job",
        resource_id=str(job.id),
        details={"report_type": body.report_type, "format": body.output_format, "checksum": checksum},
    )
    await session.commit()
    return {
        "id": str(job.id),
        "report_type": job.report_type,
        "output_format": job.output_format,
        "status": job.status,
        "checksum": job.checksum,
        "completed_at": job.completed_at.isoformat(),
    }


@router.get("/reports/{report_id}")
async def get_report(
    report_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.REPORTS_EXPORT)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    job = (
        await session.execute(
            select(ReportJobModel).where(
                ReportJobModel.id == report_id,
                ReportJobModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Report job not found in active organization.")
    return {
        "id": str(job.id),
        "report_type": job.report_type,
        "output_format": job.output_format,
        "status": job.status,
        "checksum": job.checksum,
        "created_at": job.created_at.isoformat(),
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
    }


@router.get("/reports/{report_id}/download")
async def download_report(
    report_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.REPORTS_EXPORT)),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    job = (
        await session.execute(
            select(ReportJobModel).where(
                ReportJobModel.id == report_id,
                ReportJobModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if job is None or not job.object_key:
        raise NotFoundError("Completed report artifact not found in active organization.")

    data = get_object_storage().get_tenant_object(
        organization_id=principal.organization_id,
        object_key=job.object_key,
        expected_checksum=job.checksum,
    )
    ext = "pdf" if job.output_format == "PDF" else "csv"
    media = "application/pdf" if ext == "pdf" else "text/csv"
    return Response(
        content=data,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="finguard_{job.report_type.lower()}.{ext}"',
            "X-Content-SHA256": job.checksum or "",
        },
    )
