"""REST API endpoints for financial transaction ingestion, CSV import, assessments & explanations."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Header, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_permission
from app.core.database import get_db_session
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.modules.audit.application.service import record_audit_event
from app.modules.customers.infrastructure.models import CustomerModel
from app.modules.fraud_rules.infrastructure.models import (
    FraudRuleModel,
    FraudRuleVersionModel,
    RuleEvaluationModel,
)
from app.modules.identity.domain.rbac import AuthenticatedPrincipal, PermissionCode
from app.modules.machine_learning.infrastructure.models import (
    MLModelVersionModel,
    MLPredictionModel,
)
from app.modules.risk_scoring.infrastructure.models import (
    RiskAssessmentModel,
    RiskDecisionModel,
    RiskFactorModel,
)
from app.modules.transactions.application.service import (
    ingest_transaction_idempotent,
    rescore_transaction,
)
from app.modules.transactions.infrastructure.models import (
    TransactionFeatureModel,
    TransactionMetadataModel,
    TransactionModel,
    TransactionStatusHistoryModel,
)

router = APIRouter(tags=["Transactions & Risk Scoring"])


class IngestTransactionRequest(BaseModel):
    external_reference: str = Field(min_length=2, max_length=128)
    customer_reference: str = Field(min_length=2, max_length=128)
    amount_minor: int = Field(gt=0, description="Amount strictly in integer minor units (e.g. kobo/cents)")
    currency: str = Field(default="NGN", min_length=3, max_length=3)
    transaction_type: str = Field(default="TRANSFER", max_length=32)
    channel: str = Field(default="MOBILE_BANKING", max_length=32)
    country: str = Field(default="NG", min_length=2, max_length=2)
    device_reference: str | None = Field(default=None, max_length=128)
    beneficiary_reference: str | None = Field(default=None, max_length=128)
    ip_address: str | None = Field(default=None, max_length=64)
    occurred_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)


@router.post("/transactions", status_code=status.HTTP_201_CREATED)
async def ingest_transaction(
    body: IngestTransactionRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.TRANSACTIONS_INGEST, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    client_id = principal.api_client_id or principal.actor_id
    result, http_status = await ingest_transaction_idempotent(
        session,
        organization_id=principal.organization_id,
        api_client_id=client_id,
        idempotency_key=idempotency_key,
        payload=body.model_dump(),
        provider_code="DIRECT_API",
        actor_id=principal.actor_id if principal.actor_type == "USER" else None,
    )
    response.status_code = http_status
    return result


@router.post("/transactions/import", status_code=status.HTTP_201_CREATED)
async def import_transactions_csv(
    file: UploadFile = File(...),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.TRANSACTIONS_INGEST, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise ValidationDomainError("Only .csv files are accepted for bulk transaction import.")
    raw = await file.read()
    if len(raw) > 5 * 1024 * 1024:
        raise ValidationDomainError("CSV file exceeds maximum 5 MB sandbox upload limit.")

    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    required_cols = {"external_reference", "customer_reference", "amount_minor", "currency", "channel", "occurred_at"}
    if not reader.fieldnames or not required_cols.issubset(set(reader.fieldnames)):
        raise ValidationDomainError(
            f"CSV missing required columns. Expected at least: {sorted(required_cols)}"
        )

    imported = 0
    failed = 0
    flagged = 0
    errors: list[dict[str, Any]] = []
    client_id = principal.api_client_id or principal.actor_id

    for row_num, row in enumerate(reader, start=2):
        if row_num > 502:  # Safe single-request CSV cap
            break
        try:
            amount_minor = int(row["amount_minor"])
            if amount_minor <= 0:
                raise ValueError("amount_minor must be > 0")
            payload: dict[str, Any] = {
                "external_reference": row["external_reference"].strip(),
                "customer_reference": row["customer_reference"].strip(),
                "amount_minor": amount_minor,
                "currency": (row.get("currency") or "NGN").strip().upper(),
                "transaction_type": (row.get("transaction_type") or "TRANSFER").strip().upper(),
                "channel": (row.get("channel") or "MOBILE_BANKING").strip().upper(),
                "country": (row.get("country") or "NG").strip().upper(),
                "device_reference": (row.get("device_reference") or "").strip() or None,
                "beneficiary_reference": (row.get("beneficiary_reference") or "").strip() or None,
                "occurred_at": row["occurred_at"].strip(),
            }
            res, _ = await ingest_transaction_idempotent(
                session,
                organization_id=principal.organization_id,
                api_client_id=client_id,
                idempotency_key=f"csv:{payload['external_reference']}",
                payload=payload,
                provider_code="CSV_IMPORT",
                actor_id=principal.actor_id if principal.actor_type == "USER" else None,
            )
            imported += 1
            if res.get("risk_assessment", {}).get("risk_level") in {"HIGH", "CRITICAL"}:
                flagged += 1
        except Exception as exc:
            await session.rollback()
            failed += 1
            errors.append({"row": row_num, "error": str(exc)})

    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id if principal.actor_type == "USER" else None,
        action="TRANSACTIONS_CSV_IMPORTED",
        resource_type="transaction_import",
        details={"file_name": file.filename, "imported": imported, "failed": failed, "flagged": flagged},
    )
    await session.commit()
    return {
        "file_name": file.filename,
        "status": "COMPLETED_WITH_ERRORS" if failed else "COMPLETED",
        "imported_count": imported,
        "failed_count": failed,
        "flagged_count": flagged,
        "errors": errors[:25],
    }


@router.get("/transactions")
async def list_transactions(
    search: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    risk_level: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    currency: str | None = Query(default=None),
    sort_by: str = Query(default="occurred_at"),
    sort_order: str = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.TRANSACTIONS_READ)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    scope = principal.get_permission_scope(PermissionCode.TRANSACTIONS_READ)

    latest_ra_sub = (
        select(
            RiskAssessmentModel.transaction_id,
            func.max(RiskAssessmentModel.scored_at).label("max_scored_at"),
        )
        .where(RiskAssessmentModel.organization_id == principal.organization_id)
        .group_by(RiskAssessmentModel.transaction_id)
        .subquery()
    )

    stmt = (
        select(
            TransactionModel,
            TransactionMetadataModel,
            CustomerModel,
            RiskAssessmentModel,
            RiskDecisionModel,
        )
        .join(TransactionMetadataModel, TransactionMetadataModel.transaction_id == TransactionModel.id)
        .join(CustomerModel, CustomerModel.id == TransactionModel.customer_id)
        .outerjoin(latest_ra_sub, latest_ra_sub.c.transaction_id == TransactionModel.id)
        .outerjoin(
            RiskAssessmentModel,
            (RiskAssessmentModel.transaction_id == TransactionModel.id)
            & (RiskAssessmentModel.scored_at == latest_ra_sub.c.max_scored_at),
        )
        .outerjoin(RiskDecisionModel, RiskDecisionModel.assessment_id == RiskAssessmentModel.id)
        .where(TransactionModel.organization_id == principal.organization_id)
    )

    if search:
        like_pat = f"%{search}%"
        stmt = stmt.where(
            (TransactionModel.external_reference.ilike(like_pat))
            | (CustomerModel.external_reference.ilike(like_pat))
        )
    if status_filter:
        stmt = stmt.where(TransactionModel.status == status_filter.upper())
    if risk_level:
        stmt = stmt.where(RiskAssessmentModel.risk_level == risk_level.upper())
    if channel:
        stmt = stmt.where(TransactionMetadataModel.channel == channel.upper())
    if currency:
        stmt = stmt.where(TransactionModel.currency == currency.upper())

    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()

    sort_map = {
        "occurred_at": TransactionModel.occurred_at,
        "amount_minor": TransactionModel.amount_minor,
        "risk_score": RiskAssessmentModel.risk_score,
        "created_at": TransactionModel.created_at,
    }
    sort_col = sort_map.get(sort_by, TransactionModel.occurred_at)
    order_expr = sort_col.asc() if sort_order.lower() == "asc" else sort_col.desc()

    rows = (
        await session.execute(
            stmt.order_by(order_expr, desc(TransactionModel.id))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    items = []
    mask_pii = scope == "MASKED_FEATURES_ONLY"
    for txn, meta, cust, ra, rd in rows:
        items.append(
            {
                "id": str(txn.id),
                "external_reference": txn.external_reference,
                "customer_id": str(cust.id),
                "customer_reference": "MASKED" if mask_pii else cust.external_reference,
                "provider_code": txn.provider_code,
                "amount_minor": txn.amount_minor,
                "currency": txn.currency,
                "transaction_type": txn.transaction_type,
                "channel": meta.channel,
                "country": meta.country,
                "status": txn.status,
                "occurred_at": txn.occurred_at.isoformat(),
                "risk_score": float(ra.risk_score) if ra else None,
                "risk_level": ra.risk_level if ra else None,
                "fraud_probability": float(ra.fraud_probability) if (ra and ra.fraud_probability is not None) else None,
                "recommendation": rd.recommendation if rd else None,
                "reason_codes": rd.reason_codes if rd else [],
            }
        )

    return {
        "items": items,
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "scope_applied": scope,
    }


@router.get("/transactions/{transaction_id}")
async def get_transaction_detail(
    transaction_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.TRANSACTIONS_READ)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = (
        await session.execute(
            select(TransactionModel, TransactionMetadataModel, CustomerModel)
            .join(TransactionMetadataModel, TransactionMetadataModel.transaction_id == TransactionModel.id)
            .join(CustomerModel, CustomerModel.id == TransactionModel.customer_id)
            .where(
                TransactionModel.id == transaction_id,
                TransactionModel.organization_id == principal.organization_id,
            )
        )
    ).first()
    if row is None:
        raise NotFoundError("Transaction not found in active organization.")

    txn, meta, cust = row
    feat = await session.get(TransactionFeatureModel, txn.id)
    history = (
        await session.execute(
            select(TransactionStatusHistoryModel)
            .where(
                TransactionStatusHistoryModel.transaction_id == txn.id,
                TransactionStatusHistoryModel.organization_id == principal.organization_id,
            )
            .order_by(TransactionStatusHistoryModel.changed_at.asc())
        )
    ).scalars().all()

    latest_ra = (
        await session.execute(
            select(RiskAssessmentModel)
            .where(
                RiskAssessmentModel.transaction_id == txn.id,
                RiskAssessmentModel.organization_id == principal.organization_id,
            )
            .order_by(desc(RiskAssessmentModel.scored_at))
            .limit(1)
        )
    ).scalar_one_or_none()

    latest_rd = None
    model_ver_str = None
    if latest_ra:
        latest_rd = (
            await session.execute(
                select(RiskDecisionModel).where(RiskDecisionModel.assessment_id == latest_ra.id)
            )
        ).scalar_one_or_none()
        if latest_ra.model_version_id:
            mv = await session.get(MLModelVersionModel, latest_ra.model_version_id)
            model_ver_str = mv.version if mv else None

    scope = principal.get_permission_scope(PermissionCode.TRANSACTIONS_READ)
    mask_pii = scope == "MASKED_FEATURES_ONLY"
    return {
        "id": str(txn.id),
        "organization_id": str(txn.organization_id),
        "external_reference": txn.external_reference,
        "provider_code": txn.provider_code,
        "customer": {
            "id": str(cust.id),
            "external_reference": "MASKED" if mask_pii else cust.external_reference,
            "risk_level": cust.risk_level,
            "country": cust.country,
        },
        "amount_minor": txn.amount_minor,
        "currency": txn.currency,
        "transaction_type": txn.transaction_type,
        "status": txn.status,
        "channel": meta.channel,
        "country": meta.country,
        "device_reference": "MASKED" if mask_pii else meta.device_reference,
        "beneficiary_reference": "MASKED" if mask_pii else meta.beneficiary_reference,
        "occurred_at": txn.occurred_at.isoformat(),
        "ingested_at": txn.ingested_at.isoformat(),
        "features": feat.features_json if feat else {},
        "feature_version": feat.feature_version if feat else None,
        "latest_assessment": (
            {
                "id": str(latest_ra.id),
                "risk_score": float(latest_ra.risk_score),
                "risk_level": latest_ra.risk_level,
                "fraud_probability": float(latest_ra.fraud_probability) if latest_ra.fraud_probability is not None else None,
                "ml_score": float(latest_ra.ml_score) if latest_ra.ml_score is not None else None,
                "rules_score": float(latest_ra.rules_score),
                "anomaly_score": float(latest_ra.anomaly_score) if latest_ra.anomaly_score is not None else None,
                "scoring_mode": latest_ra.scoring_mode,
                "scoring_latency_ms": float(latest_ra.scoring_latency_ms),
                "model_version": model_ver_str,
                "recommendation": latest_rd.recommendation if latest_rd else None,
                "reason_codes": latest_rd.reason_codes if latest_rd else [],
                "is_advisory": latest_rd.is_advisory if latest_rd else True,
                "scored_at": latest_ra.scored_at.isoformat(),
            }
            if latest_ra
            else None
        ),
        "status_history": [
            {
                "previous_status": h.previous_status,
                "new_status": h.new_status,
                "reason": h.reason,
                "changed_at": h.changed_at.isoformat(),
            }
            for h in history
        ],
    }


@router.get("/transactions/{transaction_id}/risk-assessments")
async def get_transaction_risk_assessments(
    transaction_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.TRANSACTIONS_READ)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(RiskAssessmentModel, RiskDecisionModel)
            .outerjoin(RiskDecisionModel, RiskDecisionModel.assessment_id == RiskAssessmentModel.id)
            .where(
                RiskAssessmentModel.transaction_id == transaction_id,
                RiskAssessmentModel.organization_id == principal.organization_id,
            )
            .order_by(desc(RiskAssessmentModel.scored_at))
        )
    ).all()
    if not rows:
        txn = (
            await session.execute(
                select(TransactionModel.id).where(
                    TransactionModel.id == transaction_id,
                    TransactionModel.organization_id == principal.organization_id,
                )
            )
        ).scalar_one_or_none()
        if txn is None:
            raise NotFoundError("Transaction not found in active organization.")

    return {
        "transaction_id": str(transaction_id),
        "items": [
            {
                "id": str(ra.id),
                "risk_score": float(ra.risk_score),
                "risk_level": ra.risk_level,
                "fraud_probability": float(ra.fraud_probability) if ra.fraud_probability is not None else None,
                "ml_score": float(ra.ml_score) if ra.ml_score is not None else None,
                "rules_score": float(ra.rules_score),
                "anomaly_score": float(ra.anomaly_score) if ra.anomaly_score is not None else None,
                "scoring_mode": ra.scoring_mode,
                "feature_version": ra.feature_version,
                "recommendation": rd.recommendation if rd else None,
                "reason_codes": rd.reason_codes if rd else [],
                "override_applied": rd.override_applied if rd else False,
                "scored_at": ra.scored_at.isoformat(),
            }
            for ra, rd in rows
        ],
    }


@router.get("/transactions/{transaction_id}/explanations")
async def get_transaction_explanations(
    transaction_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.TRANSACTIONS_READ)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ra = (
        await session.execute(
            select(RiskAssessmentModel)
            .where(
                RiskAssessmentModel.transaction_id == transaction_id,
                RiskAssessmentModel.organization_id == principal.organization_id,
            )
            .order_by(desc(RiskAssessmentModel.scored_at))
            .limit(1)
        )
    ).scalar_one_or_none()
    if ra is None:
        raise NotFoundError("No risk assessment found for this transaction in active organization.")

    factors = (
        await session.execute(
            select(RiskFactorModel)
            .where(
                RiskFactorModel.assessment_id == ra.id,
                RiskFactorModel.organization_id == principal.organization_id,
            )
            .order_by(desc(func.abs(RiskFactorModel.contribution)))
        )
    ).scalars().all()

    rule_evals = (
        await session.execute(
            select(RuleEvaluationModel, FraudRuleVersionModel, FraudRuleModel)
            .join(FraudRuleVersionModel, FraudRuleVersionModel.id == RuleEvaluationModel.rule_version_id)
            .join(FraudRuleModel, FraudRuleModel.id == FraudRuleVersionModel.rule_id)
            .where(
                RuleEvaluationModel.assessment_id == ra.id,
                RuleEvaluationModel.organization_id == principal.organization_id,
            )
        )
    ).all()

    ml_pred = (
        await session.execute(
            select(MLPredictionModel)
            .where(
                MLPredictionModel.assessment_id == ra.id,
                MLPredictionModel.organization_id == principal.organization_id,
            )
            .limit(1)
        )
    ).scalar_one_or_none()

    return {
        "transaction_id": str(transaction_id),
        "assessment_id": str(ra.id),
        "advisory_disclaimer": "Model explanations indicate statistical risk drivers and do not constitute proof of fraud.",
        "score_breakdown": {
            "final_risk_score": float(ra.risk_score),
            "ml_score": float(ra.ml_score) if ra.ml_score is not None else None,
            "fraud_probability": float(ra.fraud_probability) if ra.fraud_probability is not None else None,
            "rules_score": float(ra.rules_score),
            "anomaly_score": float(ra.anomaly_score) if ra.anomaly_score is not None else None,
            "scoring_mode": ra.scoring_mode,
        },
        "shap_contributions": ml_pred.shap_values_json if ml_pred else {},
        "risk_factors": [
            {
                "factor_code": f.factor_code,
                "source_type": f.source_type,
                "feature_name": f.feature_name,
                "contribution": float(f.contribution),
                "direction": f.direction,
                "description": f.description,
            }
            for f in factors
        ],
        "rule_evaluations": [
            {
                "rule_code": rule.code,
                "rule_name": rule.name,
                "rule_version": ver.version,
                "matched": ev.matched,
                "contribution": float(ev.contribution),
            }
            for ev, ver, rule in rule_evals
        ],
    }


@router.post("/transactions/{transaction_id}/rescore", status_code=status.HTTP_201_CREATED)
async def rescore_transaction_endpoint(
    transaction_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.TRANSACTIONS_RESCORE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    result = await rescore_transaction(
        session,
        organization_id=principal.organization_id,
        transaction_id=transaction_id,
        actor_id=principal.actor_id,
    )
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="TRANSACTION_RESCORED",
        resource_type="transaction",
        resource_id=str(transaction_id),
        details={"new_risk_score": result["risk_assessment"]["risk_score"]},
    )
    await session.commit()
    return result
