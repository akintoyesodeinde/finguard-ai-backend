"""OpenAPI 3.1 contract verification ensuring all mandatory Phase 6 endpoints exist."""

from __future__ import annotations

import pytest

from app.main import app

MANDATORY_PATHS = {
    "/api/v1/auth/login",
    "/api/v1/auth/callback",
    "/api/v1/auth/logout",
    "/api/v1/auth/me",
    "/api/v1/organizations",
    "/api/v1/organizations/{organization_id}",
    "/api/v1/users",
    "/api/v1/users/invitations",
    "/api/v1/users/{user_id}/roles",
    "/api/v1/transactions",
    "/api/v1/transactions/{transaction_id}",
    "/api/v1/transactions/import",
    "/api/v1/transactions/{transaction_id}/risk-assessments",
    "/api/v1/transactions/{transaction_id}/explanations",
    "/api/v1/transactions/{transaction_id}/rescore",
    "/api/v1/customers/{customer_id}/risk-profile",
    "/api/v1/fraud-rules",
    "/api/v1/fraud-rules/{rule_id}",
    "/api/v1/fraud-rules/{rule_id}/test",
    "/api/v1/fraud-rules/{rule_id}/publish",
    "/api/v1/risk-policies",
    "/api/v1/risk-policies/{policy_id}/activate",
    "/api/v1/alerts",
    "/api/v1/alerts/{alert_id}",
    "/api/v1/alerts/{alert_id}/acknowledge",
    "/api/v1/cases",
    "/api/v1/cases/{case_id}",
    "/api/v1/cases/{case_id}/assign",
    "/api/v1/cases/{case_id}/comments",
    "/api/v1/cases/{case_id}/evidence",
    "/api/v1/cases/{case_id}/resolve",
    "/api/v1/ml/models",
    "/api/v1/ml/training-runs",
    "/api/v1/ml/training-runs/{run_id}",
    "/api/v1/ml/models/{model_id}/metrics",
    "/api/v1/ml/model-versions/{version_id}/promote",
    "/api/v1/ml/model-versions/{version_id}/rollback",
    "/api/v1/ml/drift-reports",
    "/api/v1/analytics/overview",
    "/api/v1/analytics/fraud-trends",
    "/api/v1/analytics/risk-distribution",
    "/api/v1/reports",
    "/api/v1/reports/{report_id}",
    "/api/v1/webhooks/paystack/{integration_id}",
    "/api/v1/simulations",
    "/api/v1/simulations/{simulation_id}",
    "/api/v1/simulations/{simulation_id}/cancel",
    "/api/v1/audit-logs",
    "/api/v1/health/live",
    "/api/v1/health/ready",
}


@pytest.mark.contract
def test_canonical_openapi_contains_all_mandatory_endpoints() -> None:
    schema = app.openapi()
    paths = set(schema.get("paths", {}).keys())
    missing = MANDATORY_PATHS - paths
    assert not missing, f"Missing mandatory OpenAPI paths: {sorted(missing)}"
    assert schema["info"]["version"] == "1.0.0"
