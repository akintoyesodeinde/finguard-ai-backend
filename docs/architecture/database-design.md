# MySQL 8.4 LTS Database Design & Entity-Relationship Diagram

## Core Data Integrity Principles

1. **Authoritative System of Record:** All financial transactions, fraud evaluations, alerts, investigations, ML metadata, outbox events, and audit logs live in **MySQL 8.4 LTS (`finguard_ai_db`)** with `InnoDB`, `utf8mb4`, `STRICT_TRANS_TABLES`.
2. **Time-Ordered Primary Keys:** Every entity uses **UUIDv7 stored as `BINARY(16)`** for monotonic B-tree index insertion without page-split fragmentation.
3. **Zero Floating-Point Monetary Values:** All amounts are stored as exact integer minor units (`amount_minor BIGINT`) paired with ISO-4217 `currency CHAR(3)`.
4. **Multi-Tenant Isolation:** Every tenant-owned table includes `organization_id BINARY(16) NOT NULL` with composite tenant-first indexes `(organization_id, ...)`.
5. **Immutable Audit & Risk Snapshots:** Risk decisions reference immutable `rule_version_id`, `policy_version_id`, and `model_version_id`; `audit_logs` form a per-organization SHA-256 hash chain.

## Entity-Relationship Diagram (Core Domains)

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ ORGANIZATION_MEMBERSHIPS : has
    USERS ||--o{ ORGANIZATION_MEMBERSHIPS : belongs_to
    ORGANIZATION_MEMBERSHIPS ||--o{ MEMBERSHIP_ROLES : assigned
    ROLES ||--o{ MEMBERSHIP_ROLES : grants
    ROLES ||--o{ ROLE_PERMISSIONS : maps
    PERMISSIONS ||--o{ ROLE_PERMISSIONS : defines
    ORGANIZATIONS ||--o{ API_CLIENTS : owns
    USERS ||--o{ USER_SESSIONS : authenticates

    ORGANIZATIONS ||--o{ CUSTOMERS : serves
    CUSTOMERS ||--|| CUSTOMER_PROFILES : aggregates
    CUSTOMERS ||--o{ CUSTOMER_DEVICES : uses
    CUSTOMERS ||--o{ BENEFICIARIES : pays

    ORGANIZATIONS ||--o{ TRANSACTIONS : ingests
    CUSTOMERS ||--o{ TRANSACTIONS : initiates
    TRANSACTIONS ||--o| TRANSACTION_METADATA : attaches
    TRANSACTIONS ||--o{ TRANSACTION_FEATURES : snapshots
    TRANSACTIONS ||--o{ TRANSACTION_STATUS_HISTORY : tracks
    ORGANIZATIONS ||--o{ IDEMPOTENCY_KEYS : deduplicates

    ORGANIZATIONS ||--o{ FRAUD_RULES : configures
    FRAUD_RULES ||--o{ FRAUD_RULE_VERSIONS : versions
    TRANSACTIONS ||--o{ RULE_EVALUATIONS : evaluated_by
    FRAUD_RULE_VERSIONS ||--o{ RULE_EVALUATIONS : executed_in

    ORGANIZATIONS ||--o{ RISK_POLICIES : governs
    RISK_POLICIES ||--o{ RISK_POLICY_VERSIONS : approves
    TRANSACTIONS ||--o{ RISK_ASSESSMENTS : scored_by
    RISK_ASSESSMENTS ||--o{ RISK_FACTORS : explains
    RISK_ASSESSMENTS ||--|| RISK_DECISIONS : recommends

    TRANSACTIONS ||--o{ FRAUD_ALERTS : triggers
    ORGANIZATIONS ||--o{ INVESTIGATION_CASES : investigates
    INVESTIGATION_CASES ||--o{ CASE_ALERTS : links
    FRAUD_ALERTS ||--o{ CASE_ALERTS : grouped_into
    INVESTIGATION_CASES ||--o{ CASE_COMMENTS : notes
    INVESTIGATION_CASES ||--o{ CASE_EVIDENCE : stores_sha256
    INVESTIGATION_CASES ||--o{ CASE_STATUS_HISTORY : transitions
    TRANSACTIONS ||--o{ FRAUD_LABELS : verified_ground_truth

    ML_MODELS ||--o{ ML_MODEL_VERSIONS : versions
    ML_MODEL_VERSIONS ||--o{ ML_MODEL_METRICS : evaluated_with
    ML_MODEL_VERSIONS ||--o{ ML_MODEL_DEPLOYMENTS : promoted_via
    ML_MODEL_VERSIONS ||--o{ ML_PREDICTIONS : scores
    ML_MODEL_VERSIONS ||--o{ ML_DRIFT_REPORTS : monitored_by

    ORGANIZATIONS ||--o{ OUTBOX_EVENTS : publishes
    ORGANIZATIONS ||--o{ AUDIT_LOGS : hash_chains
    PAYMENT_PROVIDERS ||--o{ ORGANIZATION_INTEGRATIONS : configured_by
    ORGANIZATIONS ||--o{ WEBHOOK_EVENTS : receives
```

## Ordered 20-Migration Sequence (`migrations/versions/`)

All 20 migrations execute cleanly from an empty `finguard_ai_db` database to revision `0020 (head)` producing **52 domain/operational tables + `alembic_version` (53 total)**:

| Revision | Migration File & Tables Created |
|---|---|
| `0001` | `0001_organizations_and_identity.py` — `organizations`, `users`, `organization_memberships` |
| `0002` | `0002_roles_permissions_memberships.py` — `roles`, `permissions`, `role_permissions`, `membership_roles` |
| `0003` | `0003_api_clients_and_sessions.py` — `user_sessions`, `user_invitations`, `api_clients` |
| `0004` | `0004_customers_and_profiles.py` — `customers`, `customer_profiles` |
| `0005` | `0005_devices_and_beneficiaries.py` — `customer_devices`, `beneficiaries` |
| `0006` | `0006_transactions_and_metadata.py` — `transactions`, `transaction_metadata`, `transaction_features` |
| `0007` | `0007_idempotency_and_txn_history.py` — `idempotency_keys`, `transaction_status_history` |
| `0008` | `0008_fraud_rules_and_versions.py` — `fraud_rules`, `fraud_rule_versions`, `rule_evaluations` |
| `0009` | `0009_risk_policies_assessments.py` — `risk_policies`, `risk_policy_versions` (maker-checker `CHECK`), `risk_assessments`, `risk_decisions` |
| `0010` | `0010_machine_learning_registry.py` — `ml_datasets`, `ml_training_runs`, `ml_models`, `ml_model_versions`, `ml_model_metrics` (`DECIMAL(18,6)`), `ml_model_deployments`, `ml_drift_reports` |
| `0011` | `0011_predictions_and_risk_factors.py` — `ml_predictions`, `risk_factors` |
| `0012` | `0012_fraud_alerts.py` — `fraud_alerts` |
| `0013` | `0013_investigation_cases_evidence.py` — `investigation_cases`, `case_alerts`, `case_comments`, `case_evidence`, `case_status_history` |
| `0014` | `0014_provider_events_webhooks.py` — `payment_providers`, `organization_integrations`, `webhook_events` |
| `0015` | `0015_transactional_outbox.py` — `outbox_events`, `processed_events`, `dead_letter_events` |
| `0016` | `0016_notifications_and_reporting.py` — `notifications`, `reports` |
| `0017` | `0017_audit_logs.py` — `audit_logs` (SHA-256 hash-chained `previous_hash` + `event_hash`) |
| `0018` | `0018_simulation_and_fraud_labels.py` — `simulation_runs`, `fraud_labels` (maker-checker `CHECK`) |
| `0019` | `0019_composite_indexes_constraints.py` — Composite analytics, dashboard & tenant-first query indexes |
| `0020` | `0020_initial_reference_data.py` — Seeds **9 enterprise roles, 19 permissions, 90 role-permission grants, and 3 payment providers** |

See [implementation-gap-analysis.md](../implementation-gap-analysis.md) and [ADR-008](../adr/ADR-008.md) for the 8 schema reconciliations (including MySQL 8.4 Error 3823 `ON DELETE RESTRICT` on columns referenced by `CHECK` constraints).
