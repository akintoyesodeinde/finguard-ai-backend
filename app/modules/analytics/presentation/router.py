"""Real MySQL-driven financial fraud analytics endpoints (per-currency monetary KPIs)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_permission
from app.core.database import get_db_session
from app.infrastructure.persistence.redis_cache import (
    TTL_DASHBOARD_AGGREGATES_SECONDS,
    get_redis_cache,
)
from app.modules.alerts.infrastructure.models import FraudAlertModel
from app.modules.identity.domain.rbac import AuthenticatedPrincipal, PermissionCode
from app.modules.investigations.infrastructure.models import (
    FraudLabelModel,
    InvestigationCaseModel,
)
from app.modules.machine_learning.infrastructure.models import (
    MLModelMetricModel,
    MLModelVersionModel,
)
from app.modules.risk_scoring.infrastructure.models import RiskAssessmentModel
from app.modules.transactions.infrastructure.models import (
    TransactionMetadataModel,
    TransactionModel,
)

router = APIRouter(tags=["Financial Fraud Analytics"])


def _resolve_date_window(days: int, start_date: datetime | None, end_date: datetime | None) -> tuple[datetime, datetime]:
    end = (
        end_date.astimezone(UTC).replace(tzinfo=None)
        if (end_date and end_date.tzinfo)
        else (end_date or datetime.now(UTC).replace(tzinfo=None))
    )
    if start_date:
        start = start_date.astimezone(UTC).replace(tzinfo=None) if start_date.tzinfo else start_date
    else:
        start = end - timedelta(days=days)
    return start, end


@router.get("/analytics/overview")
async def analytics_overview(
    days: int = Query(default=30, ge=1, le=365),
    currency: str | None = Query(default=None),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ANALYTICS_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Return real database KPIs grouped strictly per currency (never summing across currencies)."""
    cache_id = f"overview:{days}:{currency or 'ALL'}:{start_date}:{end_date}"
    cached = await get_redis_cache().get_json(principal.organization_id, "dashboard", cache_id)
    if cached is not None:
        return cached

    start, end = _resolve_date_window(days, start_date, end_date)
    org_id = principal.organization_id

    txn_filters = [
        TransactionModel.organization_id == org_id,
        TransactionModel.occurred_at >= start,
        TransactionModel.occurred_at <= end,
    ]
    if currency:
        txn_filters.append(TransactionModel.currency == currency.upper())

    total_txns = int(
        (await session.execute(select(func.count(TransactionModel.id)).where(*txn_filters))).scalar_one()
    )

    # Per-currency total monitored transaction value (minor units)
    value_by_currency_rows = (
        await session.execute(
            select(
                TransactionModel.currency,
                func.count(TransactionModel.id),
                func.coalesce(func.sum(TransactionModel.amount_minor), 0),
            )
            .where(*txn_filters)
            .group_by(TransactionModel.currency)
        )
    ).all()
    value_by_currency = [
        {"currency": cur, "transaction_count": int(cnt), "total_amount_minor": int(amt)}
        for cur, cnt, amt in value_by_currency_rows
    ]

    # Risk assessment metrics & flagged financial exposure per currency
    ra_rows = (
        await session.execute(
            select(
                TransactionModel.currency,
                func.count(RiskAssessmentModel.id),
                func.coalesce(func.sum(TransactionModel.amount_minor), 0),
            )
            .join(RiskAssessmentModel, RiskAssessmentModel.transaction_id == TransactionModel.id)
            .where(
                *txn_filters,
                RiskAssessmentModel.risk_level.in_(["HIGH", "CRITICAL"]),
            )
            .group_by(TransactionModel.currency)
        )
    ).all()
    flagged_exposure_by_currency: list[dict[str, Any]] = [
        {"currency": cur, "flagged_count": int(cnt), "flagged_amount_minor": int(amt)}
        for cur, cnt, amt in ra_rows
    ]
    flagged_count = sum(int(cnt) for _, cnt, _ in ra_rows)

    critical_count = int(
        (
            await session.execute(
                select(func.count(RiskAssessmentModel.id))
                .join(TransactionModel, TransactionModel.id == RiskAssessmentModel.transaction_id)
                .where(*txn_filters, RiskAssessmentModel.risk_level == "CRITICAL")
            )
        ).scalar_one()
    )

    avg_latency_ms = float(
        (
            await session.execute(
                select(func.coalesce(func.avg(RiskAssessmentModel.scoring_latency_ms), 0)).where(
                    RiskAssessmentModel.organization_id == org_id,
                    RiskAssessmentModel.scored_at >= start,
                )
            )
        ).scalar_one()
    )

    open_cases = int(
        (
            await session.execute(
                select(func.count(InvestigationCaseModel.id)).where(
                    InvestigationCaseModel.organization_id == org_id,
                    InvestigationCaseModel.status.in_(
                        ["OPEN", "ASSIGNED", "INVESTIGATING", "PENDING_REVIEW", "ESCALATED"]
                    ),
                )
            )
        ).scalar_one()
    )

    confirmed_cases = int(
        (
            await session.execute(
                select(func.count(InvestigationCaseModel.id)).where(
                    InvestigationCaseModel.organization_id == org_id,
                    InvestigationCaseModel.status == "CONFIRMED",
                )
            )
        ).scalar_one()
    )

    # Confirmed fraud loss (strictly separated from flagged exposure!) via verified fraud labels
    confirmed_loss_rows = (
        await session.execute(
            select(
                TransactionModel.currency,
                func.count(FraudLabelModel.id),
                func.coalesce(func.sum(TransactionModel.amount_minor), 0),
            )
            .join(TransactionModel, TransactionModel.id == FraudLabelModel.transaction_id)
            .where(
                FraudLabelModel.organization_id == org_id,
                FraudLabelModel.label == "FRAUD",
                FraudLabelModel.verification_status == "VERIFIED",
            )
            .group_by(TransactionModel.currency)
        )
    ).all()
    confirmed_fraud_loss_by_currency = [
        {"currency": cur, "confirmed_count": int(cnt), "confirmed_loss_minor": int(amt)}
        for cur, cnt, amt in confirmed_loss_rows
    ]

    # Validated label-based FPR only when verified labels exist
    verified_labels_total = int(
        (
            await session.execute(
                select(func.count(FraudLabelModel.id)).where(
                    FraudLabelModel.organization_id == org_id,
                    FraudLabelModel.verification_status == "VERIFIED",
                )
            )
        ).scalar_one()
    )
    validated_fpr: float | None = None
    if verified_labels_total > 0:
        legit_flagged = int(
            (
                await session.execute(
                    select(func.count(FraudLabelModel.id)).where(
                        FraudLabelModel.organization_id == org_id,
                        FraudLabelModel.verification_status == "VERIFIED",
                        FraudLabelModel.label == "LEGITIMATE",
                    )
                )
            ).scalar_one()
        )
        validated_fpr = round(legit_flagged / max(1, verified_labels_total), 4)

    # Active ML model evaluation snapshot
    active_mv = (
        await session.execute(
            select(MLModelVersionModel)
            .where(MLModelVersionModel.status == "ACTIVE")
            .order_by(MLModelVersionModel.promoted_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    model_perf: dict[str, Any] = {"active_version": active_mv.version if active_mv else None}
    if active_mv:
        m_rows = (
            await session.execute(
                select(MLModelMetricModel).where(MLModelMetricModel.model_version_id == active_mv.id)
            )
        ).scalars().all()
        for mr in m_rows:
            model_perf[mr.metric_name] = float(mr.metric_value)

    # Alert severity & investigation status breakdowns
    alert_sev_rows = (
        await session.execute(
            select(FraudAlertModel.severity, func.count(FraudAlertModel.id))
            .where(FraudAlertModel.organization_id == org_id)
            .group_by(FraudAlertModel.severity)
        )
    ).all()
    case_status_rows = (
        await session.execute(
            select(InvestigationCaseModel.status, func.count(InvestigationCaseModel.id))
            .where(InvestigationCaseModel.organization_id == org_id)
            .group_by(InvestigationCaseModel.status)
        )
    ).all()
    channel_rows = (
        await session.execute(
            select(TransactionMetadataModel.channel, func.count(TransactionMetadataModel.transaction_id))
            .join(TransactionModel, TransactionModel.id == TransactionMetadataModel.transaction_id)
            .where(*txn_filters)
            .group_by(TransactionMetadataModel.channel)
        )
    ).all()

    payload = {
        "window": {"days": days, "start": start.isoformat(), "end": end.isoformat()},
        "currency_policy": "Monetary values are grouped strictly by ISO-4217 currency; no unverified FX summation is performed.",
        "kpis": {
            "total_transactions_monitored": total_txns,
            "transactions_flagged": flagged_count,
            "critical_risk_transactions": critical_count,
            "flagged_rate_pct": round((flagged_count / max(1, total_txns)) * 100.0, 2),
            "open_investigations": open_cases,
            "confirmed_fraud_cases": confirmed_cases,
            "average_scoring_latency_ms": round(avg_latency_ms, 2),
            "validated_false_positive_rate": validated_fpr,
            "verified_label_count": verified_labels_total,
        },
        "value_by_currency": value_by_currency,
        "flagged_exposure_by_currency": flagged_exposure_by_currency,
        "confirmed_fraud_loss_by_currency": confirmed_fraud_loss_by_currency,
        "model_performance": model_perf,
        "alert_severity_distribution": {sev: int(cnt) for sev, cnt in alert_sev_rows},
        "investigation_status_distribution": {st: int(cnt) for st, cnt in case_status_rows},
        "channel_distribution": {ch: int(cnt) for ch, cnt in channel_rows},
    }
    await get_redis_cache().set_json(
        principal.organization_id, "dashboard", cache_id, payload, TTL_DASHBOARD_AGGREGATES_SECONDS
    )
    return payload


@router.get("/analytics/fraud-trends")
async def analytics_fraud_trends(
    days: int = Query(default=30, ge=1, le=365),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ANALYTICS_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    start, end = _resolve_date_window(days, None, None)
    day_col = func.date(TransactionModel.occurred_at)
    rows = (
        await session.execute(
            select(
                day_col.label("day"),
                func.count(TransactionModel.id).label("total"),
                func.sum(
                    case(
                        (RiskAssessmentModel.risk_level.in_(["HIGH", "CRITICAL"]), 1),
                        else_=0,
                    )
                ).label("flagged"),
                func.sum(
                    case((RiskAssessmentModel.risk_level == "CRITICAL", 1), else_=0)
                ).label("critical"),
                func.coalesce(func.avg(RiskAssessmentModel.risk_score), 0).label("avg_score"),
            )
            .outerjoin(RiskAssessmentModel, RiskAssessmentModel.transaction_id == TransactionModel.id)
            .where(
                TransactionModel.organization_id == principal.organization_id,
                TransactionModel.occurred_at >= start,
                TransactionModel.occurred_at <= end,
            )
            .group_by(day_col)
            .order_by(day_col.asc())
        )
    ).all()

    return {
        "days": days,
        "series": [
            {
                "date": str(r.day),
                "total_transactions": int(r.total or 0),
                "flagged_transactions": int(r.flagged or 0),
                "critical_transactions": int(r.critical or 0),
                "average_risk_score": round(float(r.avg_score or 0.0), 2),
            }
            for r in rows
        ],
    }


@router.get("/analytics/risk-distribution")
async def analytics_risk_distribution(
    days: int = Query(default=30, ge=1, le=365),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ANALYTICS_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    start, end = _resolve_date_window(days, None, None)
    rows = (
        await session.execute(
            select(RiskAssessmentModel.risk_level, func.count(RiskAssessmentModel.id))
            .where(
                RiskAssessmentModel.organization_id == principal.organization_id,
                RiskAssessmentModel.scored_at >= start,
                RiskAssessmentModel.scored_at <= end,
            )
            .group_by(RiskAssessmentModel.risk_level)
        )
    ).all()

    dist = {"LOW": 0, "MEDIUM": 0, "HIGH": 0, "CRITICAL": 0}
    for level, cnt in rows:
        if level in dist:
            dist[level] = int(cnt)
    return {"days": days, "distribution": dist}
