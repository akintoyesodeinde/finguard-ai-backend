"""Deterministic unit tests for fraud detection rules engine and hybrid risk scoring engine."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.modules.fraud_rules.domain.engine import (
    DEFAULT_SANDBOX_RULES,
    ActiveRuleSpec,
    RuleValidationError,
    evaluate_rules,
    validate_condition_tree,
)
from app.modules.risk_scoring.domain.engine import (
    Recommendation,
    RiskLevel,
    RiskPolicyConfig,
    compute_hybrid_risk,
)


def _build_default_specs() -> list[ActiveRuleSpec]:
    return [
        ActiveRuleSpec(
            rule_id=uuid.uuid4(),
            rule_version_id=uuid.uuid4(),
            code=r["code"],
            name=r["name"],
            version=1,
            priority=r["priority"],
            weight=r["weight"],
            conditions=r["conditions"],
            is_mandatory_override=r["is_mandatory_override"],
            override_recommendation=r["override_recommendation"],
        )
        for r in DEFAULT_SANDBOX_RULES
    ]


@pytest.mark.unit
def test_default_sandbox_rules_count_and_validation() -> None:
    assert len(DEFAULT_SANDBOX_RULES) >= 15
    for rule in DEFAULT_SANDBOX_RULES:
        validate_condition_tree(rule["conditions"])


@pytest.mark.unit
def test_rejects_disallowed_fields_and_arbitrary_code() -> None:
    with pytest.raises(RuleValidationError):
        validate_condition_tree({"field": "__import__('os').system", "op": "eq", "value": 1})
    with pytest.raises(RuleValidationError):
        validate_condition_tree({"field": "amount_minor", "op": "eval", "value": "1+1"})


@pytest.mark.unit
def test_deterministic_rule_evaluation_low_vs_ato_override() -> None:
    specs = _build_default_specs()
    benign_ctx = {
        "amount_minor": 2_500_000,
        "amount_to_average_ratio": 1.1,
        "transaction_count_1h": 1,
        "transaction_count_24h": 2,
        "total_amount_24h": 5_000_000,
        "device_seen_before": 1,
        "beneficiary_seen_before": 1,
        "account_age_days": 300,
        "hours_since_last_transaction": 12.0,
        "failed_transaction_count": 0,
        "channel_risk_score": 0.35,
        "historical_anomaly_score": 12.0,
        "currency": "NGN",
        "channel": "MOBILE_BANKING",
        "country": "NG",
        "transaction_type": "TRANSFER",
        "hour_of_day": 14,
        "rapid_channel_change": 0,
        "location_anomaly": 0,
    }
    res_low = evaluate_rules(specs, benign_ctx)
    assert res_low.rules_score == Decimal("0.00")
    assert res_low.matched_reason_codes == []
    assert not res_low.mandatory_override

    ato_ctx = {
        **benign_ctx,
        "amount_minor": 600_000_000,
        "amount_to_average_ratio": 9.5,
        "transaction_count_1h": 6,
        "device_seen_before": 0,
        "beneficiary_seen_before": 0,
        "location_anomaly": 1,
        "country": "GB",
    }
    res_ato = evaluate_rules(specs, ato_ctx)
    assert res_ato.rules_score == Decimal("100.00")
    assert res_ato.mandatory_override is True
    assert res_ato.override_recommendation == "DECLINE"
    assert "ACCOUNT_TAKEOVER_RISK" in res_ato.matched_reason_codes
    assert "MANDATORY_EXTREME_ATO_OVERRIDE" in res_ato.matched_reason_codes


@pytest.mark.unit
def test_hybrid_formula_exact_weights_and_bands() -> None:
    # 0.60*90 + 0.25*80 + 0.15*60 = 54 + 20 + 9 = 83.00 -> CRITICAL / REVIEW
    res = compute_hybrid_risk(
        fraud_probability=0.90,
        rules_score=Decimal("80.00"),
        anomaly_score=60.0,
        matched_rule_codes=["UNUSUAL_AMOUNT"],
        ml_available=True,
    )
    assert res.risk_score == Decimal("83.00")
    assert res.risk_level == RiskLevel.CRITICAL
    assert res.recommendation == Recommendation.REVIEW
    assert res.is_advisory is True


@pytest.mark.unit
def test_ml_unavailable_never_silently_returns_low_risk_or_allow() -> None:
    res = compute_hybrid_risk(
        fraud_probability=None,
        rules_score=Decimal("0.00"),
        anomaly_score=None,
        matched_rule_codes=[],
        ml_available=False,
        policy=RiskPolicyConfig(fallback_mode="RULES_ONLY_REVIEW"),
    )
    assert res.recommendation == Recommendation.REVIEW
    assert res.risk_level in {RiskLevel.HIGH, RiskLevel.CRITICAL}
    assert res.scoring_mode == "RULES_ONLY_FALLBACK"

    res_unavail = compute_hybrid_risk(
        fraud_probability=None,
        rules_score=Decimal("0.00"),
        anomaly_score=None,
        matched_rule_codes=[],
        ml_available=False,
        policy=RiskPolicyConfig(fallback_mode="UNAVAILABLE"),
    )
    assert res_unavail.recommendation == Recommendation.UNAVAILABLE


@pytest.mark.unit
def test_invalid_policy_weights_rejected() -> None:
    with pytest.raises(ValueError):
        RiskPolicyConfig(
            ml_weight=Decimal("0.50"),
            rules_weight=Decimal("0.50"),
            anomaly_weight=Decimal("0.50"),
        ).validate()
