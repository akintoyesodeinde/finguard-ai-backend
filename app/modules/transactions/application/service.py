"""Core financial transaction ingestion, idempotency, feature extraction, and hybrid scoring service."""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import (
    ConflictError,
    IdempotencyConflictError,
    InvalidStateTransitionError,
    NotFoundError,
)
from app.core.security import canonical_json_hash, sha256_hex
from app.core.telemetry import (
    FRAUD_ALERTS_CREATED_TOTAL,
    FRAUD_SCORING_DURATION_SECONDS,
    FRAUD_SCORING_FAILURES_TOTAL,
    TRANSACTIONS_INGESTED_TOTAL,
    get_logger,
)
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.messaging.events import DomainEventType
from app.infrastructure.messaging.outbox import enqueue_outbox_event
from app.infrastructure.persistence.redis_cache import (
    TTL_ACTIVE_RULES_SECONDS,
    TTL_CUSTOMER_FEATURES_SECONDS,
    get_redis_cache,
)
from app.modules.alerts.infrastructure.models import FraudAlertModel
from app.modules.customers.infrastructure.models import (
    BeneficiaryModel,
    CustomerDeviceModel,
    CustomerModel,
    CustomerProfileModel,
)
from app.modules.fraud_rules.domain.engine import (
    ActiveRuleSpec,
    evaluate_rules,
)
from app.modules.fraud_rules.infrastructure.models import (
    FraudRuleModel,
    FraudRuleVersionModel,
    RuleEvaluationModel,
)
from app.modules.machine_learning.infrastructure.models import (
    MLModelVersionModel,
    MLPredictionModel,
)
from app.modules.risk_scoring.domain.engine import (
    RiskPolicyConfig,
    compute_hybrid_risk,
)
from app.modules.risk_scoring.infrastructure.models import (
    RiskAssessmentModel,
    RiskDecisionModel,
    RiskFactorModel,
    RiskPolicyModel,
    RiskPolicyVersionModel,
)
from app.modules.transactions.infrastructure.models import (
    IdempotencyKeyModel,
    TransactionFeatureModel,
    TransactionMetadataModel,
    TransactionModel,
    TransactionStatusHistoryModel,
)
from ml.features.pipeline import FEATURE_VERSION, extract_live_features
from ml.inference.engine import get_inference_engine

logger = get_logger(__name__)

LEGAL_TXN_TRANSITIONS: dict[str | None, set[str]] = {
    None: {"RECEIVED"},
    "RECEIVED": {"SCORING", "SCORING_FAILED"},
    "SCORING": {"SCORED", "SCORING_FAILED"},
    "SCORING_FAILED": {"SCORING"},
    "SCORED": {"SCORING"},  # Rescore creates a new risk_assessment
}


async def _record_txn_status(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    transaction: TransactionModel,
    new_status: str,
    reason: str | None = None,
    changed_by: uuid.UUID | None = None,
) -> None:
    prev = transaction.status if transaction.status != new_status else None
    if prev is not None and new_status not in LEGAL_TXN_TRANSITIONS.get(prev, set()):
        raise InvalidStateTransitionError(
            f"Illegal transaction status transition: {prev} -> {new_status}"
        )
    transaction.status = new_status
    session.add(
        TransactionStatusHistoryModel(
            id=generate_uuid7(),
            organization_id=organization_id,
            transaction_id=transaction.id,
            previous_status=prev,
            new_status=new_status,
            reason=reason,
            changed_by=changed_by,
        )
    )


async def _load_active_rules(
    session: AsyncSession, organization_id: uuid.UUID
) -> list[ActiveRuleSpec]:
    cache = get_redis_cache()
    cached = await cache.get_json(organization_id, "active_rules", "v1")
    if isinstance(cached, list) and cached:
        return [
            ActiveRuleSpec(
                rule_id=uuid.UUID(r["rule_id"]),
                rule_version_id=uuid.UUID(r["rule_version_id"]),
                code=r["code"],
                name=r["name"],
                version=int(r["version"]),
                priority=int(r["priority"]),
                weight=Decimal(str(r["weight"])),
                conditions=r["conditions"],
                is_mandatory_override=bool(r["is_mandatory_override"]),
                override_recommendation=r["override_recommendation"],
            )
            for r in cached
        ]

    rows = (
        await session.execute(
            select(FraudRuleModel, FraudRuleVersionModel)
            .join(
                FraudRuleVersionModel,
                FraudRuleModel.active_version_id == FraudRuleVersionModel.id,
            )
            .where(
                FraudRuleModel.organization_id == organization_id,
                FraudRuleModel.status == "ACTIVE",
            )
        )
    ).all()

    specs = [
        ActiveRuleSpec(
            rule_id=rule.id,
            rule_version_id=ver.id,
            code=rule.code,
            name=rule.name,
            version=ver.version,
            priority=ver.priority,
            weight=ver.weight,
            conditions=ver.conditions_json,
            is_mandatory_override=ver.is_mandatory_override,
            override_recommendation=ver.override_recommendation,
        )
        for rule, ver in rows
    ]

    if specs:
        await cache.set_json(
            organization_id,
            "active_rules",
            "v1",
            [
                {
                    "rule_id": str(s.rule_id),
                    "rule_version_id": str(s.rule_version_id),
                    "code": s.code,
                    "name": s.name,
                    "version": s.version,
                    "priority": s.priority,
                    "weight": str(s.weight),
                    "conditions": s.conditions,
                    "is_mandatory_override": s.is_mandatory_override,
                    "override_recommendation": s.override_recommendation,
                }
                for s in specs
            ],
            TTL_ACTIVE_RULES_SECONDS,
        )
    return specs


async def _load_active_policy(
    session: AsyncSession, organization_id: uuid.UUID
) -> tuple[RiskPolicyConfig, uuid.UUID | None, str]:
    row = (
        await session.execute(
            select(RiskPolicyModel, RiskPolicyVersionModel)
            .join(
                RiskPolicyVersionModel,
                RiskPolicyModel.active_version_id == RiskPolicyVersionModel.id,
            )
            .where(
                RiskPolicyModel.organization_id == organization_id,
                RiskPolicyModel.status == "ACTIVE",
            )
            .limit(1)
        )
    ).first()
    if row is None:
        return RiskPolicyConfig(fallback_mode=get_settings().ML_FALLBACK_MODE), None, "default-v1"

    policy, ver = row
    w = ver.weights_json or {}
    t = ver.thresholds_json or {}
    cfg = RiskPolicyConfig(
        ml_weight=Decimal(str(w.get("ml", "0.60"))),
        rules_weight=Decimal(str(w.get("rules", "0.25"))),
        anomaly_weight=Decimal(str(w.get("anomaly", "0.15"))),
        low_max=Decimal(str(t.get("low_max", "29.99"))),
        medium_max=Decimal(str(t.get("medium_max", "59.99"))),
        high_max=Decimal(str(t.get("high_max", "79.99"))),
        fallback_mode=ver.fallback_mode or get_settings().ML_FALLBACK_MODE,
    )
    return cfg, ver.id, f"{policy.name.lower().replace(' ', '-')}-v{ver.version}"


async def _get_active_model_version_row(
    session: AsyncSession,
) -> MLModelVersionModel | None:
    return (
        await session.execute(
            select(MLModelVersionModel)
            .where(MLModelVersionModel.status == "ACTIVE")
            .order_by(desc(MLModelVersionModel.promoted_at), desc(MLModelVersionModel.created_at))
            .limit(1)
        )
    ).scalar_one_or_none()


async def _ensure_customer_and_entities(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    customer_reference: str,
    country: str,
    device_reference: str | None,
    beneficiary_reference: str | None,
    occurred_at: datetime,
) -> tuple[CustomerModel, CustomerProfileModel, CustomerDeviceModel | None, bool, BeneficiaryModel | None, bool]:
    customer = (
        await session.execute(
            select(CustomerModel).where(
                CustomerModel.organization_id == organization_id,
                CustomerModel.external_reference == customer_reference,
            )
        )
    ).scalar_one_or_none()

    if customer is None:
        customer = CustomerModel(
            id=generate_uuid7(),
            organization_id=organization_id,
            external_reference=customer_reference,
            display_name=customer_reference,
            account_opened_at=occurred_at - timedelta(days=30),
            country=country.upper(),
            risk_level="LOW",
            status="ACTIVE",
        )
        session.add(customer)
        await session.flush()

    profile = await session.get(CustomerProfileModel, customer.id)
    if profile is None:
        profile = CustomerProfileModel(
            customer_id=customer.id,
            organization_id=organization_id,
            average_amount=0,
            std_amount=0,
            max_amount=0,
            transaction_count=0,
            failed_transaction_count=0,
            distinct_device_count=0,
            distinct_beneficiary_count=0,
            historical_anomaly_score=Decimal("10.00"),
        )
        session.add(profile)
        await session.flush()

    device_model: CustomerDeviceModel | None = None
    device_seen_before = False
    if device_reference:
        fp_hash = sha256_hex(f"{organization_id}:{device_reference}")
        device_model = (
            await session.execute(
                select(CustomerDeviceModel).where(
                    CustomerDeviceModel.organization_id == organization_id,
                    CustomerDeviceModel.customer_id == customer.id,
                    CustomerDeviceModel.fingerprint_hash == fp_hash,
                )
            )
        ).scalar_one_or_none()
        if device_model is not None:
            device_seen_before = True
            device_model.last_seen_at = occurred_at
        else:
            device_model = CustomerDeviceModel(
                id=generate_uuid7(),
                organization_id=organization_id,
                customer_id=customer.id,
                fingerprint_hash=fp_hash,
                device_label=device_reference[:128],
                is_trusted=False,
                first_seen_at=occurred_at,
                last_seen_at=occurred_at,
            )
            session.add(device_model)
            await session.flush()

    ben_model: BeneficiaryModel | None = None
    ben_seen_before = False
    if beneficiary_reference:
        ben_hash = sha256_hex(f"{organization_id}:{beneficiary_reference}")
        ben_model = (
            await session.execute(
                select(BeneficiaryModel).where(
                    BeneficiaryModel.organization_id == organization_id,
                    BeneficiaryModel.customer_id == customer.id,
                    BeneficiaryModel.beneficiary_reference_hash == ben_hash,
                )
            )
        ).scalar_one_or_none()
        if ben_model is not None:
            ben_seen_before = True
            ben_model.last_seen_at = occurred_at
        else:
            ben_model = BeneficiaryModel(
                id=generate_uuid7(),
                organization_id=organization_id,
                customer_id=customer.id,
                beneficiary_reference_hash=ben_hash,
                beneficiary_alias=beneficiary_reference[:128],
                country=country.upper(),
                first_seen_at=occurred_at,
                last_seen_at=occurred_at,
            )
            session.add(ben_model)
            await session.flush()

    return customer, profile, device_model, device_seen_before, ben_model, ben_seen_before


async def _compute_rolling_windows_from_mysql(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    customer_id: uuid.UUID,
    occurred_at: datetime,
    exclude_txn_id: uuid.UUID,
) -> tuple[int, int, int]:
    """Point-in-time rolling window query strictly prior to occurred_at."""
    window_1h = occurred_at - timedelta(hours=1)
    window_24h = occurred_at - timedelta(hours=24)

    tx_1h = (
        await session.execute(
            select(func.count(TransactionModel.id)).where(
                TransactionModel.organization_id == organization_id,
                TransactionModel.customer_id == customer_id,
                TransactionModel.id != exclude_txn_id,
                TransactionModel.occurred_at >= window_1h,
                TransactionModel.occurred_at < occurred_at,
            )
        )
    ).scalar_one()

    row_24h = (
        await session.execute(
            select(
                func.count(TransactionModel.id),
                func.coalesce(func.sum(TransactionModel.amount_minor), 0),
            ).where(
                TransactionModel.organization_id == organization_id,
                TransactionModel.customer_id == customer_id,
                TransactionModel.id != exclude_txn_id,
                TransactionModel.occurred_at >= window_24h,
                TransactionModel.occurred_at < occurred_at,
            )
        )
    ).one()

    return int(tx_1h), int(row_24h[0]), int(row_24h[1])


async def score_persisted_transaction(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    transaction: TransactionModel,
    metadata: TransactionMetadataModel,
    customer: CustomerModel,
    profile: CustomerProfileModel,
    device_seen_before: bool,
    beneficiary_seen_before: bool,
    actor_id: uuid.UUID | None = None,
    force_ml_unavailable: bool = False,
) -> dict[str, Any]:
    """Execute feature extraction, fraud rules, ML + Isolation Forest, SHAP, hybrid decision & outbox."""
    t_start = time.perf_counter()
    await _record_txn_status(
        session,
        organization_id=organization_id,
        transaction=transaction,
        new_status="SCORING",
        reason="Hybrid risk assessment started",
        changed_by=actor_id,
    )

    tx_1h, tx_24h, amt_24h = await _compute_rolling_windows_from_mysql(
        session,
        organization_id=organization_id,
        customer_id=customer.id,
        occurred_at=transaction.occurred_at,
        exclude_txn_id=transaction.id,
    )

    feat_out = extract_live_features(
        amount_minor=transaction.amount_minor,
        currency=transaction.currency,
        channel=metadata.channel,
        country=metadata.country,
        transaction_type=transaction.transaction_type,
        occurred_at=transaction.occurred_at,
        customer_average_amount=profile.average_amount if profile.transaction_count > 0 else None,
        customer_account_opened_at=customer.account_opened_at,
        customer_last_transaction_at=profile.last_transaction_at,
        customer_last_channel=profile.last_channel,
        customer_home_country=customer.country,
        customer_failed_count=profile.failed_transaction_count,
        customer_historical_anomaly_score=float(profile.historical_anomaly_score),
        tx_count_1h=tx_1h,
        tx_count_24h=tx_24h,
        total_amount_24h=amt_24h,
        device_seen_before=device_seen_before,
        beneficiary_seen_before=beneficiary_seen_before,
    )

    # Persist or update point-in-time feature snapshot
    existing_feat = await session.get(TransactionFeatureModel, transaction.id)
    if existing_feat is None:
        session.add(
            TransactionFeatureModel(
                transaction_id=transaction.id,
                organization_id=organization_id,
                feature_version=feat_out.feature_version,
                features_json=feat_out.model_features,
                missing_feature_count=feat_out.missing_feature_count,
            )
        )
    else:
        existing_feat.feature_version = feat_out.feature_version
        existing_feat.features_json = feat_out.model_features
        existing_feat.missing_feature_count = feat_out.missing_feature_count

    # Cache customer behavioral snapshot in Redis (60s TTL, non-authoritative)
    await get_redis_cache().set_json(
        organization_id,
        "customer_features",
        str(customer.id),
        {
            "average_amount": profile.average_amount,
            "tx_count_1h": tx_1h,
            "tx_count_24h": tx_24h,
            "total_amount_24h": amt_24h,
        },
        TTL_CUSTOMER_FEATURES_SECONDS,
    )

    # 1. Evaluate deterministic fraud detection rules
    active_rules = await _load_active_rules(session, organization_id)
    rules_res = evaluate_rules(active_rules, feat_out.rule_context)

    # 2. Execute ML + Isolation Forest + SHAP inference with timeout protection
    settings = get_settings()
    model_version_row = await _get_active_model_version_row(session)
    ml_res = None
    if not force_ml_unavailable:
        engine = get_inference_engine()
        try:
            ml_res = await asyncio.wait_for(
                asyncio.to_thread(
                    engine.predict,
                    feat_out.model_features,
                    missing_feature_count=feat_out.missing_feature_count,
                ),
                timeout=settings.ML_INFERENCE_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            logger.warning("ml_inference_timeout_or_error", error=str(exc))
            FRAUD_SCORING_FAILURES_TOTAL.labels(reason="ml_timeout").inc()

    ml_available = bool(ml_res is not None and ml_res.available)
    if not ml_available:
        FRAUD_SCORING_FAILURES_TOTAL.labels(reason="ml_unavailable").inc()

    # 3. Hybrid risk decision
    policy_cfg, policy_version_id, policy_label = await _load_active_policy(
        session, organization_id
    )
    hybrid = compute_hybrid_risk(
        fraud_probability=ml_res.fraud_probability if (ml_res and ml_available) else None,
        rules_score=rules_res.rules_score,
        anomaly_score=ml_res.anomaly_score if (ml_res and ml_available) else None,
        matched_rule_codes=rules_res.matched_reason_codes,
        mandatory_override=rules_res.mandatory_override,
        override_recommendation=rules_res.override_recommendation,
        policy=policy_cfg,
        ml_available=ml_available,
    )

    all_reasons = list(dict.fromkeys(hybrid.reason_codes + (ml_res.top_reason_codes if ml_res else [])))
    elapsed_sec = time.perf_counter() - t_start
    elapsed_ms = Decimal(str(round(elapsed_sec * 1000.0, 2)))

    assessment_id = generate_uuid7()
    assessment = RiskAssessmentModel(
        id=assessment_id,
        organization_id=organization_id,
        transaction_id=transaction.id,
        model_version_id=model_version_row.id if (model_version_row and ml_available) else None,
        policy_version_id=policy_version_id,
        feature_version=FEATURE_VERSION,
        risk_score=hybrid.risk_score,
        risk_level=hybrid.risk_level.value,
        fraud_probability=(
            Decimal(str(round(ml_res.fraud_probability, 8)))
            if (ml_res and ml_res.fraud_probability is not None)
            else None
        ),
        ml_score=hybrid.normalized_ml_score,
        rules_score=hybrid.rules_score,
        anomaly_score=hybrid.normalized_anomaly_score,
        scoring_mode=hybrid.scoring_mode,
        scoring_latency_ms=elapsed_ms,
    )
    session.add(assessment)
    await session.flush()

    decision = RiskDecisionModel(
        id=generate_uuid7(),
        organization_id=organization_id,
        assessment_id=assessment.id,
        recommendation=hybrid.recommendation.value,
        reason_codes=all_reasons,
        override_applied=hybrid.override_applied,
        is_advisory=True,
    )
    session.add(decision)

    # Persist deterministic rule evaluations & rule risk factors
    for ev in rules_res.evaluations:
        session.add(
            RuleEvaluationModel(
                id=generate_uuid7(),
                organization_id=organization_id,
                transaction_id=transaction.id,
                assessment_id=assessment.id,
                rule_version_id=ev.rule_version_id,
                matched=ev.matched,
                contribution=ev.contribution,
                reason_code=ev.rule_code,
                evaluation_details_json={"rule_name": ev.rule_name, "version": ev.version},
            )
        )
        if ev.matched:
            session.add(
                RiskFactorModel(
                    id=generate_uuid7(),
                    organization_id=organization_id,
                    assessment_id=assessment.id,
                    factor_code=ev.rule_code,
                    source_type="RULE",
                    feature_name=None,
                    contribution=ev.contribution,
                    direction="INCREASES_RISK",
                    description=f"Triggered fraud rule '{ev.rule_name}' (v{ev.version})",
                )
            )

    # Persist ML prediction + SHAP factors
    if ml_res and ml_available:
        if model_version_row is not None:
            session.add(
                MLPredictionModel(
                    id=generate_uuid7(),
                    organization_id=organization_id,
                    transaction_id=transaction.id,
                    assessment_id=assessment.id,
                    model_version_id=model_version_row.id,
                    probability=Decimal(str(round(ml_res.fraud_probability or 0.0, 8))),
                    anomaly_score=(
                        Decimal(str(round(ml_res.anomaly_score, 2)))
                        if ml_res.anomaly_score is not None
                        else None
                    ),
                    inference_latency_ms=Decimal(str(round(ml_res.inference_latency_ms, 2))),
                    shap_values_json=ml_res.shap_contributions,
                )
            )
        for feat_name, shap_val in sorted(
            ml_res.shap_contributions.items(), key=lambda kv: abs(kv[1]), reverse=True
        )[:6]:
            session.add(
                RiskFactorModel(
                    id=generate_uuid7(),
                    organization_id=organization_id,
                    assessment_id=assessment.id,
                    factor_code=f"SHAP_{feat_name.upper()}",
                    source_type="ML_SHAP",
                    feature_name=feat_name,
                    contribution=Decimal(str(round(shap_val, 4))),
                    direction="INCREASES_RISK" if shap_val >= 0 else "DECREASES_RISK",
                    description=f"SHAP model contribution for feature '{feat_name}'",
                )
            )

    # Update customer behavioral profile AFTER scoring
    prev_n = profile.transaction_count
    new_n = prev_n + 1
    profile.average_amount = int(((profile.average_amount * prev_n) + transaction.amount_minor) / new_n)
    profile.max_amount = max(profile.max_amount, transaction.amount_minor)
    profile.transaction_count = new_n
    profile.last_transaction_at = transaction.occurred_at
    profile.last_channel = metadata.channel
    profile.last_country = metadata.country
    if hybrid.normalized_anomaly_score is not None:
        profile.historical_anomaly_score = (
            (profile.historical_anomaly_score * Decimal("0.80"))
            + (hybrid.normalized_anomaly_score * Decimal("0.20"))
        ).quantize(Decimal("0.01"))
    if hybrid.risk_level.value in {"HIGH", "CRITICAL"}:
        customer.risk_level = hybrid.risk_level.value

    await _record_txn_status(
        session,
        organization_id=organization_id,
        transaction=transaction,
        new_status="SCORED",
        reason=f"Scored via {hybrid.scoring_mode} (score={hybrid.risk_score})",
        changed_by=actor_id,
    )

    # Auto-generate deduplicated fraud alert when risk meets policy alert threshold
    alert_id: uuid.UUID | None = None
    if hybrid.risk_level.value in {"HIGH", "CRITICAL"} or hybrid.recommendation.value in {
        "REVIEW",
        "DECLINE",
    }:
        dedup_key = f"txn:{transaction.id}:{hybrid.risk_level.value}"
        existing_alert = (
            await session.execute(
                select(FraudAlertModel).where(
                    FraudAlertModel.organization_id == organization_id,
                    FraudAlertModel.dedup_key == dedup_key,
                )
            )
        ).scalar_one_or_none()
        if existing_alert is None:
            alert = FraudAlertModel(
                id=generate_uuid7(),
                organization_id=organization_id,
                transaction_id=transaction.id,
                assessment_id=assessment.id,
                dedup_key=dedup_key,
                severity=hybrid.risk_level.value,
                status="OPEN",
                title=f"{hybrid.risk_level.value} risk alert on {transaction.external_reference}",
                summary=(
                    f"Advisory recommendation: {hybrid.recommendation.value}. "
                    f"Score={hybrid.risk_score}. Reasons={', '.join(all_reasons[:5])}"
                ),
            )
            session.add(alert)
            await session.flush()
            alert_id = alert.id
            FRAUD_ALERTS_CREATED_TOTAL.labels(severity=hybrid.risk_level.value).inc()
            await enqueue_outbox_event(
                session,
                organization_id=organization_id,
                aggregate_type="fraud_alert",
                aggregate_id=alert.id,
                event_type=DomainEventType.FRAUD_ALERT_CREATED,
                payload={
                    "alert_id": str(alert.id),
                    "transaction_id": str(transaction.id),
                    "severity": alert.severity,
                    "recommendation": hybrid.recommendation.value,
                },
            )

    if rules_res.matched_reason_codes:
        await enqueue_outbox_event(
            session,
            organization_id=organization_id,
            aggregate_type="transaction",
            aggregate_id=transaction.id,
            event_type=DomainEventType.FRAUD_RULE_MATCHED,
            payload={
                "transaction_id": str(transaction.id),
                "matched_rules": rules_res.matched_reason_codes,
                "rules_score": float(rules_res.rules_score),
            },
        )

    await enqueue_outbox_event(
        session,
        organization_id=organization_id,
        aggregate_type="transaction",
        aggregate_id=transaction.id,
        event_type=DomainEventType.TRANSACTION_SCORED,
        payload={
            "transaction_id": str(transaction.id),
            "assessment_id": str(assessment.id),
            "risk_score": float(hybrid.risk_score),
            "risk_level": hybrid.risk_level.value,
            "recommendation": hybrid.recommendation.value,
        },
    )

    FRAUD_SCORING_DURATION_SECONDS.labels(mode=hybrid.scoring_mode).observe(elapsed_sec)
    TRANSACTIONS_INGESTED_TOTAL.labels(
        channel=metadata.channel,
        currency=transaction.currency,
        status=transaction.status,
    ).inc()

    return {
        "transaction_id": str(transaction.id),
        "external_reference": transaction.external_reference,
        "status": transaction.status,
        "alert_id": str(alert_id) if alert_id else None,
        "risk_assessment": {
            "assessment_id": str(assessment.id),
            "risk_score": float(hybrid.risk_score),
            "risk_level": hybrid.risk_level.value,
            "recommendation": hybrid.recommendation.value,
            "fraud_probability": (
                float(ml_res.fraud_probability)
                if (ml_res and ml_res.fraud_probability is not None)
                else None
            ),
            "ml_score": float(hybrid.normalized_ml_score)
            if hybrid.normalized_ml_score is not None
            else None,
            "rules_score": float(hybrid.rules_score),
            "anomaly_score": float(hybrid.normalized_anomaly_score)
            if hybrid.normalized_anomaly_score is not None
            else None,
            "scoring_mode": hybrid.scoring_mode,
            "model_version": (
                ml_res.model_version if (ml_res and ml_available) else "unavailable"
            ),
            "policy_version": policy_label,
            "feature_version": FEATURE_VERSION,
            "reason_codes": all_reasons,
            "is_advisory": True,
        },
        "environment": "SANDBOX",
    }


async def ingest_transaction_idempotent(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    api_client_id: uuid.UUID,
    idempotency_key: str | None,
    payload: dict[str, Any],
    provider_code: str = "DIRECT_API",
    actor_id: uuid.UUID | None = None,
    force_ml_unavailable: bool = False,
) -> tuple[dict[str, Any], int]:
    """Atomically ingest and score a transaction with DB-backed idempotency & race safety."""
    canonical_payload = {
        "external_reference": payload["external_reference"],
        "customer_reference": payload["customer_reference"],
        "amount_minor": int(payload["amount_minor"]),
        "currency": str(payload["currency"]).upper(),
        "transaction_type": str(payload["transaction_type"]).upper(),
        "channel": str(payload["channel"]).upper(),
        "country": str(payload["country"]).upper(),
        "device_reference": payload.get("device_reference"),
        "beneficiary_reference": payload.get("beneficiary_reference"),
        "occurred_at": str(payload["occurred_at"]),
    }
    req_hash = canonical_json_hash(canonical_payload)
    idem_record: IdempotencyKeyModel | None = None

    # Step 1: Atomic DB-enforced idempotency claim (concurrency-safe via UNIQUE constraint)
    if idempotency_key:
        try:
            async with session.begin_nested():
                idem_record = IdempotencyKeyModel(
                    id=generate_uuid7(),
                    organization_id=organization_id,
                    api_client_id=api_client_id,
                    idempotency_key=idempotency_key,
                    request_hash=req_hash,
                    status="IN_PROGRESS",
                    http_status_code=202,
                    expires_at=datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=24),
                )
                session.add(idem_record)
                await session.flush()
        except IntegrityError as exc:
            existing = (
                await session.execute(
                    select(IdempotencyKeyModel).where(
                        IdempotencyKeyModel.organization_id == organization_id,
                        IdempotencyKeyModel.api_client_id == api_client_id,
                        IdempotencyKeyModel.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                raise ConflictError("Concurrent idempotency conflict; please retry.") from exc
            if existing.request_hash != req_hash:
                raise IdempotencyConflictError(
                    "Idempotency-Key was already used with a different transaction payload."
                ) from exc
            if existing.response_json is not None:
                return existing.response_json, existing.http_status_code
            return (
                {
                    "transaction_id": str(existing.transaction_id)
                    if existing.transaction_id
                    else None,
                    "external_reference": payload["external_reference"],
                    "status": "SCORING",
                    "environment": "SANDBOX",
                },
                202,
            )

    occurred_raw = payload["occurred_at"]
    if isinstance(occurred_raw, datetime):
        occurred_at = occurred_raw.astimezone(UTC).replace(tzinfo=None) if occurred_raw.tzinfo else occurred_raw
    else:
        parsed = datetime.fromisoformat(str(occurred_raw).replace("Z", "+00:00"))
        occurred_at = parsed.astimezone(UTC).replace(tzinfo=None) if parsed.tzinfo else parsed

    # Step 2: Upsert customer, profile, device, beneficiary
    (
        customer,
        profile,
        device_model,
        device_seen_before,
        ben_model,
        ben_seen_before,
    ) = await _ensure_customer_and_entities(
        session,
        organization_id=organization_id,
        customer_reference=payload["customer_reference"],
        country=payload["country"],
        device_reference=payload.get("device_reference"),
        beneficiary_reference=payload.get("beneficiary_reference"),
        occurred_at=occurred_at,
    )

    # Step 3: Persist canonical transaction (protected by UNIQUE(org, provider, external_reference))
    txn = TransactionModel(
        id=generate_uuid7(),
        organization_id=organization_id,
        customer_id=customer.id,
        provider_code=provider_code,
        external_reference=payload["external_reference"],
        amount_minor=int(payload["amount_minor"]),
        currency=str(payload["currency"]).upper(),
        transaction_type=str(payload["transaction_type"]).upper(),
        status="RECEIVED",
        occurred_at=occurred_at,
    )
    try:
        async with session.begin_nested():
            session.add(txn)
            await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            f"Transaction with external_reference '{payload['external_reference']}' already exists for provider '{provider_code}'."
        ) from exc

    meta = TransactionMetadataModel(
        transaction_id=txn.id,
        organization_id=organization_id,
        channel=str(payload["channel"]).upper(),
        country=str(payload["country"]).upper(),
        device_id=device_model.id if device_model else None,
        device_reference=payload.get("device_reference"),
        beneficiary_id=ben_model.id if ben_model else None,
        beneficiary_reference=payload.get("beneficiary_reference"),
        ip_hash=sha256_hex(payload["ip_address"]) if payload.get("ip_address") else None,
        extra_json=payload.get("metadata") or {},
    )
    session.add(meta)
    session.add(
        TransactionStatusHistoryModel(
            id=generate_uuid7(),
            organization_id=organization_id,
            transaction_id=txn.id,
            previous_status=None,
            new_status="RECEIVED",
            reason=f"Ingested via {provider_code}",
            changed_by=actor_id,
        )
    )
    await enqueue_outbox_event(
        session,
        organization_id=organization_id,
        aggregate_type="transaction",
        aggregate_id=txn.id,
        event_type=DomainEventType.TRANSACTION_RECEIVED,
        payload={
            "transaction_id": str(txn.id),
            "external_reference": txn.external_reference,
            "amount_minor": txn.amount_minor,
            "currency": txn.currency,
        },
    )

    # Step 4: Synchronous hybrid risk scoring
    response_body = await score_persisted_transaction(
        session,
        organization_id=organization_id,
        transaction=txn,
        metadata=meta,
        customer=customer,
        profile=profile,
        device_seen_before=device_seen_before,
        beneficiary_seen_before=ben_seen_before,
        actor_id=actor_id,
        force_ml_unavailable=force_ml_unavailable,
    )

    http_code = 201
    if idem_record is not None:
        idem_record.status = "COMPLETED"
        idem_record.http_status_code = http_code
        idem_record.transaction_id = txn.id
        idem_record.response_json = response_body

    await session.commit()
    return response_body, http_code


async def rescore_transaction(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    transaction_id: uuid.UUID,
    actor_id: uuid.UUID,
) -> dict[str, Any]:
    """Append a brand-new historical risk assessment without overwriting previous decisions."""
    txn = (
        await session.execute(
            select(TransactionModel).where(
                TransactionModel.id == transaction_id,
                TransactionModel.organization_id == organization_id,
            )
        )
    ).scalar_one_or_none()
    if txn is None:
        raise NotFoundError("Transaction not found in active organization.")

    meta = await session.get(TransactionMetadataModel, txn.id)
    customer = await session.get(CustomerModel, txn.customer_id)
    profile = await session.get(CustomerProfileModel, txn.customer_id)
    if meta is None or customer is None or profile is None:
        raise NotFoundError("Transaction metadata or customer profile missing.")

    result = await score_persisted_transaction(
        session,
        organization_id=organization_id,
        transaction=txn,
        metadata=meta,
        customer=customer,
        profile=profile,
        device_seen_before=meta.device_id is not None,
        beneficiary_seen_before=meta.beneficiary_id is not None,
        actor_id=actor_id,
    )
    await session.commit()
    return result
