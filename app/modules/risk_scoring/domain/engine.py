"""Pure Python Hybrid Financial Risk Scoring Engine (Phase 10).

Combines:
1. Supervised ML probability score (default weight 0.60)
2. Deterministic fraud rules score (default weight 0.25)
3. Unsupervised Isolation Forest anomaly score (default weight 0.15)
4. Mandatory policy overrides (DECLINE)
5. Explicitly approved failure fallback modes (NEVER silently ALLOW when ML fails)
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


class RiskLevel(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class Recommendation(StrEnum):
    ALLOW = "ALLOW"
    STEP_UP = "STEP_UP"
    REVIEW = "REVIEW"
    DECLINE = "DECLINE"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class RiskPolicyConfig:
    ml_weight: Decimal = Decimal("0.60")
    rules_weight: Decimal = Decimal("0.25")
    anomaly_weight: Decimal = Decimal("0.15")
    low_max: Decimal = Decimal("29.99")
    medium_max: Decimal = Decimal("59.99")
    high_max: Decimal = Decimal("79.99")
    fallback_mode: str = "RULES_ONLY_REVIEW"

    def validate(self) -> None:
        total = self.ml_weight + self.rules_weight + self.anomaly_weight
        if abs(total - Decimal("1.00")) > Decimal("0.001"):
            raise ValueError(f"Risk policy weights must sum to 1.00, got {total}.")
        for name, val in [
            ("ml_weight", self.ml_weight),
            ("rules_weight", self.rules_weight),
            ("anomaly_weight", self.anomaly_weight),
        ]:
            if val < Decimal("0") or val > Decimal("1"):
                raise ValueError(f"{name} must be between 0 and 1, got {val}.")
        if not (Decimal("0") <= self.low_max < self.medium_max < self.high_max < Decimal("100")):
            raise ValueError("Policy thresholds must satisfy 0 <= low_max < medium_max < high_max < 100.")
        if self.fallback_mode not in {"RULES_ONLY_REVIEW", "UNAVAILABLE"}:
            raise ValueError(f"Invalid fallback_mode: {self.fallback_mode}")


@dataclass(frozen=True)
class HybridRiskResult:
    risk_score: Decimal
    risk_level: RiskLevel
    recommendation: Recommendation
    normalized_ml_score: Decimal | None
    rules_score: Decimal
    normalized_anomaly_score: Decimal | None
    scoring_mode: str
    override_applied: bool
    reason_codes: list[str]
    is_advisory: bool = True


def _clamp_100(value: Decimal) -> Decimal:
    return max(Decimal("0.00"), min(Decimal("100.00"), value)).quantize(Decimal("0.01"))


def classify_score(
    risk_score: Decimal, policy: RiskPolicyConfig
) -> tuple[RiskLevel, Recommendation]:
    if risk_score <= policy.low_max:
        return RiskLevel.LOW, Recommendation.ALLOW
    if risk_score <= policy.medium_max:
        return RiskLevel.MEDIUM, Recommendation.STEP_UP
    if risk_score <= policy.high_max:
        return RiskLevel.HIGH, Recommendation.REVIEW
    return RiskLevel.CRITICAL, Recommendation.REVIEW


def compute_hybrid_risk(
    *,
    fraud_probability: float | None,
    rules_score: Decimal,
    anomaly_score: float | None,
    matched_rule_codes: list[str],
    mandatory_override: bool = False,
    override_recommendation: str | None = None,
    policy: RiskPolicyConfig | None = None,
    ml_available: bool = True,
) -> HybridRiskResult:
    """Compute final hybrid risk score, risk level, and advisory recommendation."""
    cfg = policy or RiskPolicyConfig()
    cfg.validate()

    clamped_rules = _clamp_100(rules_score)
    reasons = list(dict.fromkeys(matched_rule_codes))

    # 1. Mandatory policy override takes precedence regardless of ML status
    if mandatory_override:
        rec = (
            Recommendation(override_recommendation)
            if (
                override_recommendation is not None
                and override_recommendation in Recommendation._value2member_map_
            )
            else Recommendation.DECLINE
        )
        ml_norm = (
            _clamp_100(Decimal(str(fraud_probability * 100.0)))
            if (ml_available and fraud_probability is not None)
            else None
        )
        anom_norm = (
            _clamp_100(Decimal(str(anomaly_score)))
            if (ml_available and anomaly_score is not None)
            else None
        )
        return HybridRiskResult(
            risk_score=Decimal("100.00"),
            risk_level=RiskLevel.CRITICAL,
            recommendation=rec,
            normalized_ml_score=ml_norm,
            rules_score=clamped_rules,
            normalized_anomaly_score=anom_norm,
            scoring_mode="POLICY_OVERRIDE",
            override_applied=True,
            reason_codes=reasons or ["MANDATORY_POLICY_OVERRIDE"],
        )

    # 2. Approved fallback when ML model is unavailable (NEVER silently ALLOW!)
    if not ml_available or fraud_probability is None:
        reasons.append("ML_MODEL_UNAVAILABLE_FALLBACK")
        if cfg.fallback_mode == "UNAVAILABLE":
            return HybridRiskResult(
                risk_score=max(clamped_rules, Decimal("65.00")),
                risk_level=RiskLevel.HIGH,
                recommendation=Recommendation.UNAVAILABLE,
                normalized_ml_score=None,
                rules_score=clamped_rules,
                normalized_anomaly_score=None,
                scoring_mode="UNAVAILABLE",
                override_applied=False,
                reason_codes=reasons,
            )
        # RULES_ONLY_REVIEW: rules score elevated to at least REVIEW threshold
        fallback_score = max(clamped_rules, Decimal("60.00"))
        level = RiskLevel.CRITICAL if fallback_score > cfg.high_max else RiskLevel.HIGH
        return HybridRiskResult(
            risk_score=fallback_score,
            risk_level=level,
            recommendation=Recommendation.REVIEW,
            normalized_ml_score=None,
            rules_score=clamped_rules,
            normalized_anomaly_score=None,
            scoring_mode="RULES_ONLY_FALLBACK",
            override_applied=False,
            reason_codes=reasons,
        )

    # 3. Standard hybrid calculation: 0.60*ML + 0.25*Rules + 0.15*Anomaly
    ml_norm = _clamp_100(Decimal(str(fraud_probability * 100.0)))
    anom_norm = (
        _clamp_100(Decimal(str(anomaly_score))) if anomaly_score is not None else Decimal("0.00")
    )

    weighted = (
        (cfg.ml_weight * ml_norm)
        + (cfg.rules_weight * clamped_rules)
        + (cfg.anomaly_weight * anom_norm)
    )
    final_score = _clamp_100(weighted)
    risk_level, recommendation = classify_score(final_score, cfg)

    if ml_norm >= Decimal("70.00") and "HIGH_ML_FRAUD_PROBABILITY" not in reasons:
        reasons.insert(0, "HIGH_ML_FRAUD_PROBABILITY")
    if anom_norm >= Decimal("70.00") and "ISOLATION_FOREST_ANOMALY" not in reasons:
        reasons.append("ISOLATION_FOREST_ANOMALY")

    return HybridRiskResult(
        risk_score=final_score,
        risk_level=risk_level,
        recommendation=recommendation,
        normalized_ml_score=ml_norm,
        rules_score=clamped_rules,
        normalized_anomaly_score=anom_norm,
        scoring_mode="HYBRID",
        override_applied=False,
        reason_codes=reasons,
    )
