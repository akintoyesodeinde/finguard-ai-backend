"""Safe sandbox reset script permitted ONLY when SANDBOX_MODE=true and ALLOW_SANDBOX_RESET=true."""

from __future__ import annotations

import asyncio

from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import dispose_engine, get_engine

RESET_TABLES_ORDER = [
    "fraud_labels",
    "simulation_runs",
    "audit_logs",
    "report_jobs",
    "notifications",
    "processed_events",
    "outbox_events",
    "webhook_deliveries",
    "provider_events",
    "organization_integrations",
    "case_status_history",
    "case_evidence",
    "case_comments",
    "case_alerts",
    "investigation_cases",
    "fraud_alerts",
    "risk_factors",
    "ml_predictions",
    "ml_drift_reports",
    "ml_model_deployments",
    "ml_model_metrics",
    "ml_model_versions",
    "ml_models",
    "ml_training_runs",
    "ml_datasets",
    "approval_requests",
    "risk_decisions",
    "risk_assessments",
    "risk_policy_versions",
    "risk_policies",
    "rule_evaluations",
    "fraud_rule_versions",
    "fraud_rules",
    "transaction_status_history",
    "idempotency_keys",
    "transaction_features",
    "transaction_metadata",
    "transactions",
    "beneficiaries",
    "customer_devices",
    "customer_profiles",
    "customers",
    "user_sessions",
    "api_clients",
    "membership_roles",
    "organization_memberships",
    "users",
    "organizations",
]


async def reset_sandbox() -> None:
    settings = get_settings()
    if not (settings.SANDBOX_MODE and settings.ALLOW_SANDBOX_RESET):
        raise RuntimeError(
            "Refusing to reset database: requires SANDBOX_MODE=true and ALLOW_SANDBOX_RESET=true."
        )
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        for tbl in RESET_TABLES_ORDER:
            await conn.execute(text(f"DELETE FROM `{tbl}`"))
        await conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))
    await dispose_engine()
    print(f"Sandbox reset completed across {len(RESET_TABLES_ORDER)} tenant/operational tables.")


if __name__ == "__main__":
    asyncio.run(reset_sandbox())
