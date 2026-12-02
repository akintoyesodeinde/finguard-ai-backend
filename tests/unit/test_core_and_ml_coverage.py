"""High-coverage unit tests for core resilience, telemetry redaction, storage, UUIDv7, RBAC, and ML evaluation."""

from __future__ import annotations

import uuid
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
import pyotp
import pytest

from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    IdempotencyConflictError,
    InvalidStateTransitionError,
    MakerCheckerViolationError,
    NotFoundError,
    RateLimitExceededError,
    UnauthorizedError,
    ValidationDomainError,
)
from app.core.resilience import (
    CircuitBreaker,
    CircuitBreakerOpenError,
    CircuitState,
    retry_with_backoff,
)
from app.core.security import (
    generate_opaque_token,
    generate_totp_secret,
    hash_secret,
    verify_secret,
    verify_totp_code,
)
from app.core.telemetry import (
    _redact_sensitive_processor,
    get_correlation_id,
    set_correlation_id,
)
from app.core.uuidv7 import (
    bytes_to_str,
    bytes_to_uuid,
    generate_uuid7,
    generate_uuid7_bytes,
    uuid_to_bytes,
)
from app.infrastructure.storage.object_storage import LocalObjectStorage
from app.modules.fraud_rules.domain.engine import (
    ActiveRuleSpec,
    RuleValidationError,
    evaluate_rules,
    validate_condition_tree,
)
from app.modules.identity.domain.rbac import (
    AuthenticatedPrincipal,
    PermissionCode,
    RoleName,
    check_maker_checker_distinct,
)
from app.modules.risk_scoring.domain.engine import (
    Recommendation,
    RiskLevel,
    RiskPolicyConfig,
    compute_hybrid_risk,
)
from ml.evaluation.evaluate import evaluate_classifier, select_validation_threshold
from ml.features.pipeline import CORE_FEATURE_NAMES


@pytest.mark.unit
@pytest.mark.asyncio
async def test_circuit_breaker_transitions_and_retry_backoff() -> None:
    cb = CircuitBreaker("paystack-test", failure_threshold=2, recovery_timeout_seconds=0.01)
    assert cb.state == CircuitState.CLOSED

    async def _fail() -> str:
        raise RuntimeError("transient upstream timeout")

    with pytest.raises(RuntimeError):
        await cb.call_async(_fail)
    assert cb.state == CircuitState.CLOSED

    with pytest.raises(RuntimeError):
        await cb.call_async(_fail)
    assert cb.state == CircuitState.OPEN

    cb.recovery_timeout_seconds = 60.0
    with pytest.raises(CircuitBreakerOpenError):
        await cb.call_async(_fail)

    cb.recovery_timeout_seconds = 0.0
    assert cb.state == CircuitState.HALF_OPEN

    async def _ok() -> str:
        return "recovered"

    assert await cb.call_async(_ok) == "recovered"
    assert cb.state == CircuitState.CLOSED

    attempts = {"n": 0}

    async def _flaky() -> int:
        attempts["n"] += 1
        if attempts["n"] < 2:
            raise ValueError("temporary")
        return 42

    res = await retry_with_backoff(
        _flaky, max_attempts=3, base_delay_seconds=0.001, max_delay_seconds=0.005
    )
    assert res == 42 and attempts["n"] == 2

    with pytest.raises(RuntimeError):
        await retry_with_backoff(
            _fail, max_attempts=2, base_delay_seconds=0.001, max_delay_seconds=0.005
        )


@pytest.mark.unit
def test_telemetry_pii_and_secret_redaction_and_uuidv7() -> None:
    set_correlation_id("corr-test-123")
    assert get_correlation_id() == "corr-test-123"
    event = _redact_sensitive_processor(
        None,
        "info",
        {
            "event": "auth_attempt",
            "password": "SuperSecretPassword123!",
            "api_key": "fg_live_secret",
            "nested": {"authorization": "Bearer abc", "safe": "ok"},
            "note": "Contact user@example.com about transaction",
        },
    )
    assert event["password"] == "[REDACTED]"
    assert event["api_key"] == "[REDACTED]"
    assert event["nested"]["authorization"] == "[REDACTED]"
    assert event["nested"]["safe"] == "ok"
    assert "user@example.com" not in event["note"]
    assert event["correlation_id"] == "corr-test-123"

    import time

    u1 = generate_uuid7()
    time.sleep(0.002)
    u2 = generate_uuid7()
    assert u1.version == 7
    assert u1 < u2
    raw = uuid_to_bytes(u1)
    assert len(raw) == 16
    assert bytes_to_uuid(raw) == u1
    assert bytes_to_str(raw) == str(u1)
    assert len(generate_uuid7_bytes()) == 16


@pytest.mark.unit
def test_security_hashing_totp_and_domain_exceptions() -> None:
    tok = generate_opaque_token(24)
    assert len(tok) >= 24
    pw_hash = hash_secret("FinGuard!Strong#2026")
    assert verify_secret(pw_hash, "FinGuard!Strong#2026") is True
    assert verify_secret(pw_hash, "WrongPassword") is False

    secret = generate_totp_secret()
    code = pyotp.TOTP(secret).now()
    assert verify_totp_code(secret, code) is True
    assert verify_totp_code("", code) is False

    assert UnauthorizedError("u").status_code == 401
    assert ForbiddenError("f").status_code == 403
    assert MakerCheckerViolationError("m").status_code == 403
    assert NotFoundError("n").status_code == 404
    assert ConflictError("c").status_code == 409
    assert IdempotencyConflictError("i").status_code == 409
    assert InvalidStateTransitionError("s").status_code == 409
    assert ValidationDomainError("v").status_code == 422
    assert RateLimitExceededError("r").status_code == 429


@pytest.mark.unit
def test_local_object_storage_tenant_path_and_checksum(tmp_path: Path) -> None:
    store = LocalObjectStorage(root_dir=str(tmp_path))
    org_a = uuid.uuid4()
    org_b = uuid.uuid4()
    data = b"FinGuard AI forensic evidence payload"
    object_key, checksum = store.put_tenant_object(
        organization_id=org_a,
        category="evidence",
        filename="sample.txt",
        content=data,
        content_type="text/plain",
    )
    assert object_key.startswith(f"tenants/{org_a}/evidence/")
    assert len(checksum) == 64

    loaded = store.get_tenant_object(org_a, object_key, expected_checksum=checksum)
    assert loaded == data

    # Cross-tenant object access MUST be blocked fail-closed
    with pytest.raises(ForbiddenError):
        store.get_tenant_object(org_b, object_key)


@pytest.mark.unit
def test_rbac_scopes_maker_checker_and_rule_operators() -> None:
    actor_a = uuid.uuid4()
    actor_b = uuid.uuid4()
    org_id = uuid.uuid4()

    analyst = AuthenticatedPrincipal(
        actor_id=actor_a,
        actor_type="USER",
        organization_id=org_id,
        email="analyst@sandbox.example",
        full_name="Fraud Analyst",
        roles=frozenset({RoleName.FRAUD_ANALYST.value}),
        permission_scopes={
            PermissionCode.ALERTS_READ.value: "FULL",
            PermissionCode.AUDIT_READ.value: "OWN_ACTIVITY_ONLY",
        },
    )
    assert analyst.has_permission(PermissionCode.ALERTS_READ) is True
    assert analyst.has_permission(PermissionCode.FRAUD_RULES_CONFIGURE) is False
    assert analyst.get_permission_scope(PermissionCode.AUDIT_READ) == "OWN_ACTIVITY_ONLY"
    assert analyst.has_role(RoleName.FRAUD_ANALYST) is True
    assert analyst.is_demo_viewer_only() is False

    viewer = AuthenticatedPrincipal(
        actor_id=actor_b,
        actor_type="USER",
        organization_id=org_id,
        email="viewer@sandbox.example",
        full_name="Demo Viewer",
        roles=frozenset({RoleName.DEMO_VIEWER.value}),
        permission_scopes={PermissionCode.ANALYTICS_READ.value: "FULL"},
    )
    assert viewer.is_demo_viewer_only() is True
    assert check_maker_checker_distinct(actor_a, actor_b) is True
    assert check_maker_checker_distinct(actor_a, actor_a) is False
    assert check_maker_checker_distinct(None, actor_a) is True

    rule = ActiveRuleSpec(
        rule_id=uuid.uuid4(),
        rule_version_id=uuid.uuid4(),
        code="TEST_COMPOUND",
        name="Compound operator coverage",
        version=1,
        priority=10,
        weight=Decimal("35.0"),
        conditions={
            "all": [
                {"field": "amount_minor", "op": "between", "value": [1000, 500000]},
                {"field": "country", "op": "not_in", "value": ["US", "GB"]},
                {"field": "channel", "op": "neq", "value": "BRANCH"},
                {"field": "account_age_days", "op": "lt", "value": 30},
                {"field": "failed_transaction_count", "op": "lte", "value": 5},
                {"any": [{"field": "device_seen_before", "op": "eq", "value": 0}]},
            ]
        },
        is_mandatory_override=False,
    )
    validate_condition_tree(rule.conditions)
    out = evaluate_rules(
        [rule],
        {
            "amount_minor": 250000,
            "country": "NG",
            "channel": "API",
            "account_age_days": 5,
            "failed_transaction_count": 2,
            "device_seen_before": 0,
        },
    )
    assert out.matched_reason_codes == ["TEST_COMPOUND"]
    assert out.rules_score == Decimal("35.00")

    with pytest.raises(RuleValidationError):
        validate_condition_tree({"field": "amount_minor", "op": "between", "value": [10]})

    bad_policy = RiskPolicyConfig(
        ml_weight=Decimal("0.90"),
        rules_weight=Decimal("0.30"),
        anomaly_weight=Decimal("0.10"),
    )
    with pytest.raises(ValueError):
        bad_policy.validate()

    low = compute_hybrid_risk(
        fraud_probability=0.05,
        anomaly_score=10.0,
        rules_score=Decimal("0.00"),
        matched_rule_codes=[],
        ml_available=True,
    )
    assert low.risk_level == RiskLevel.LOW and low.recommendation == Recommendation.ALLOW

    med = compute_hybrid_risk(
        fraud_probability=0.50,
        anomaly_score=30.0,
        rules_score=Decimal("30.00"),
        matched_rule_codes=["RULE_A"],
        ml_available=True,
    )
    assert med.risk_level == RiskLevel.MEDIUM and med.recommendation == Recommendation.STEP_UP


@pytest.mark.ml
def test_ml_evaluation_threshold_and_metrics_computation() -> None:
    rng = np.random.default_rng(7)
    y_true = np.array([0] * 190 + [1] * 10)
    y_prob = np.concatenate([rng.uniform(0.01, 0.25, 190), rng.uniform(0.65, 0.99, 10)])
    thr = select_validation_threshold(y_true, y_prob, max_fpr=0.02)
    assert 0.05 <= thr <= 0.95

    X_dummy = pd.DataFrame(
        np.zeros((len(y_true), len(CORE_FEATURE_NAMES))),
        columns=list(CORE_FEATURE_NAMES),
    )
    metrics = evaluate_classifier(
        y_true=y_true,
        y_prob=y_prob,
        threshold=thr,
        predict_fn=lambda x: np.full(len(x), 0.1),
        X_test=X_dummy,
        baseline_pr_auc=0.40,
    )
    assert metrics["recall"] >= 0.80
    assert metrics["false_positive_rate"] <= 0.02
    assert metrics["promotion_gate_passed"] is True
    assert metrics["confusion_matrix"]["tp"] >= 8
