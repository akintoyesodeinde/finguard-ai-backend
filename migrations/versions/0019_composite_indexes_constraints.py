"""0019 Composite indexes and constraints.

Revision ID: 0019_composite_indexes_constraints
Revises: 0018_simulation_and_fraud_labels
Create Date: 2026-11-24 05:48:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Mandatory database-enforced uniqueness constraints (Section 9.3)
    op.create_unique_constraint(
        "uq_transactions_org_provider_extref",
        "transactions",
        ["organization_id", "provider_code", "external_reference"],
    )
    op.create_unique_constraint(
        "uq_idempotency_org_client_key",
        "idempotency_keys",
        ["organization_id", "api_client_id", "idempotency_key"],
    )
    op.create_unique_constraint(
        "uq_provider_events_org_provider_event",
        "provider_events",
        ["organization_id", "provider_code", "provider_event_id"],
    )
    op.create_unique_constraint(
        "uq_processed_events_consumer_event",
        "processed_events",
        ["consumer_name", "event_id"],
    )

    # Tenant-scoped composite query indexes for financial analytics, history & queues
    op.create_index("ix_txns_org_occurred", "transactions", ["organization_id", "occurred_at"])
    op.create_index("ix_txns_org_customer_occurred", "transactions", ["organization_id", "customer_id", "occurred_at"])
    op.create_index("ix_txns_org_status_created", "transactions", ["organization_id", "status", "created_at"])
    op.create_index("ix_txn_meta_org_channel", "transaction_metadata", ["organization_id", "channel"])
    op.create_index("ix_txn_history_txn", "transaction_status_history", ["organization_id", "transaction_id", "changed_at"])
    op.create_index("ix_idempotency_expires", "idempotency_keys", ["expires_at"])

    op.create_index("ix_customers_org_risk", "customers", ["organization_id", "risk_level"])
    op.create_index("ix_profiles_org_customer", "customer_profiles", ["organization_id", "customer_id"])

    op.create_index("ix_rules_org_status", "fraud_rules", ["organization_id", "status"])
    op.create_index("ix_rule_evals_org_txn", "rule_evaluations", ["organization_id", "transaction_id"])

    op.create_index("ix_assessments_org_txn_scored", "risk_assessments", ["organization_id", "transaction_id", "scored_at"])
    op.create_index("ix_assessments_org_level_scored", "risk_assessments", ["organization_id", "risk_level", "scored_at"])
    op.create_index("ix_risk_factors_org_assessment", "risk_factors", ["organization_id", "assessment_id"])
    op.create_index("ix_approvals_org_status", "approval_requests", ["organization_id", "status", "created_at"])

    op.create_index("ix_alerts_org_status_sev", "fraud_alerts", ["organization_id", "status", "severity", "created_at"])
    op.create_index("ix_cases_org_status_assignee", "investigation_cases", ["organization_id", "status", "assigned_to", "priority"])
    op.create_index("ix_fraud_labels_org_status", "fraud_labels", ["organization_id", "verification_status"])

    op.create_index("ix_ml_preds_org_txn", "ml_predictions", ["organization_id", "transaction_id"])
    op.create_index("ix_ml_drift_model_date", "ml_drift_reports", ["model_version_id", "report_date"])

    op.create_index("ix_outbox_unpublished", "outbox_events", ["published_at", "created_at"])
    op.create_index("ix_audit_org_created", "audit_logs", ["organization_id", "created_at"])
    op.create_index("ix_audit_org_action", "audit_logs", ["organization_id", "action", "created_at"])
    op.create_index("ix_notifications_user_status", "notifications", ["organization_id", "user_id", "status", "created_at"])
    op.create_index("ix_reports_org_created", "report_jobs", ["organization_id", "created_at"])
    op.create_index("ix_simulations_org_created", "simulation_runs", ["organization_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_simulations_org_created", table_name="simulation_runs")
    op.drop_index("ix_reports_org_created", table_name="report_jobs")
    op.drop_index("ix_notifications_user_status", table_name="notifications")
    op.drop_index("ix_audit_org_action", table_name="audit_logs")
    op.drop_index("ix_audit_org_created", table_name="audit_logs")
    op.drop_index("ix_outbox_unpublished", table_name="outbox_events")
    op.drop_index("ix_ml_drift_model_date", table_name="ml_drift_reports")
    op.drop_index("ix_ml_preds_org_txn", table_name="ml_predictions")
    op.drop_index("ix_fraud_labels_org_status", table_name="fraud_labels")
    op.drop_index("ix_cases_org_status_assignee", table_name="investigation_cases")
    op.drop_index("ix_alerts_org_status_sev", table_name="fraud_alerts")
    op.drop_index("ix_approvals_org_status", table_name="approval_requests")
    op.drop_index("ix_risk_factors_org_assessment", table_name="risk_factors")
    op.drop_index("ix_assessments_org_level_scored", table_name="risk_assessments")
    op.drop_index("ix_assessments_org_txn_scored", table_name="risk_assessments")
    op.drop_index("ix_rule_evals_org_txn", table_name="rule_evaluations")
    op.drop_index("ix_rules_org_status", table_name="fraud_rules")
    op.drop_index("ix_profiles_org_customer", table_name="customer_profiles")
    op.drop_index("ix_customers_org_risk", table_name="customers")
    op.drop_index("ix_idempotency_expires", table_name="idempotency_keys")
    op.drop_index("ix_txn_history_txn", table_name="transaction_status_history")
    op.drop_index("ix_txn_meta_org_channel", table_name="transaction_metadata")
    op.drop_index("ix_txns_org_status_created", table_name="transactions")
    op.drop_index("ix_txns_org_customer_occurred", table_name="transactions")
    op.drop_index("ix_txns_org_occurred", table_name="transactions")
    op.drop_constraint("uq_processed_events_consumer_event", "processed_events", type_="unique")
    op.drop_constraint("uq_provider_events_org_provider_event", "provider_events", type_="unique")
    op.drop_constraint("uq_idempotency_org_client_key", "idempotency_keys", type_="unique")
    op.drop_constraint("uq_transactions_org_provider_extref", "transactions", type_="unique")
