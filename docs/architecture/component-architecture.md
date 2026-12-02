# C4 Level 3 — Backend Clean Architecture & Modular Monolith Components

## Clean Architecture Layering

FinGuard AI strictly enforces dependency inversion across its 15 domain modules. Automated architectural boundary tests (`tests/unit/test_architecture_boundaries.py`) statically inspect AST imports on every test run to guarantee that **zero files under `app/modules/*/domain/` import FastAPI, SQLAlchemy, Redis, Celery, boto3, or Paystack adapters**.

```mermaid
flowchart TB
    subgraph Presentation["Presentation Layer (app/api & modules/*/presentation)"]
        Routers["FastAPI Routers (72 OpenAPI 3.1 Paths)"]
        Deps["Auth, RBAC, CSRF & Tenant Dependencies"]
        Schemas["Pydantic v2 Request / Response Contracts"]
    end

    subgraph Application["Application Layer (modules/*/application)"]
        TxSvc["Transaction Ingestion & Scoring Orchestrator"]
        AuditSvc["Hash-Chained Audit Service"]
        OIDCSvc["OIDC + PKCE Token & JWKS Verifier"]
    end

    subgraph Domain["Pure Domain Layer (modules/*/domain) — ZERO Framework Imports"]
        RBAC["9 Roles, 19 Permissions, Limited Scopes & Maker-Checker"]
        RuleEngine["Declarative JSON Fraud Rule Engine (10 Categories, 16 Rules)"]
        RiskEngine["Hybrid Risk Scorer (0.60 ML / 0.25 Rules / 0.15 Anomaly + Fallback)"]
    end

    subgraph Infrastructure["Infrastructure Layer (app/core, infrastructure, modules/*/infrastructure, ml)"]
        SQLModels["SQLAlchemy 2.x Async ORM (52 Tables, BINARY(16) UUIDv7)"]
        RedisCache["Redis Cache & Sliding-Window Counters"]
        OutboxInfra["Transactional Outbox & Processed Event Guard"]
        PaystackAdapter["Paystack Test Mode Adapter (Live-Key Guard + HMAC-SHA512)"]
        ObjStore["Private Local / S3 Object Storage (SHA-256 Verified)"]
        MLInfer["ML Inference & SHAP Explainability Engine"]
    end

    Presentation --> Application
    Presentation --> Domain
    Application --> Domain
    Application --> Infrastructure
    Infrastructure --> Domain
```

## 15 Domain Modules

| # | Module (`app/modules/...`) | Owned Responsibilities | Key Tables |
|---|---|---|---|
| 1 | `identity` | OIDC+PKCE login, `HttpOnly` sessions, MFA (TOTP), 9 RBAC roles, 19 permissions, API clients | `users`, `roles`, `permissions`, `role_permissions`, `membership_roles`, `api_clients`, `user_sessions`, `user_invitations` |
| 2 | `organizations` | Multi-tenant onboarding, tenant status, organization memberships | `organizations`, `organization_memberships` |
| 3 | `customers` | Customer entities, behavioral risk profiles, devices, beneficiaries | `customers`, `customer_profiles`, `customer_devices`, `beneficiaries` |
| 4 | `transactions` | Idempotent ingestion, CSV bulk import, feature snapshot, status transitions | `transactions`, `transaction_metadata`, `transaction_features`, `transaction_status_history`, `idempotency_keys` |
| 5 | `fraud_rules` | Declarative AST rule builder, sandbox dry-run testing, immutable versioning | `fraud_rules`, `fraud_rule_versions`, `rule_evaluations` |
| 6 | `risk_scoring` | Configurable policies, maker-checker policy approval, hybrid risk calculation | `risk_policies`, `risk_policy_versions`, `risk_assessments`, `risk_factors`, `risk_decisions` |
| 7 | `alerts` | Suspicious transaction alert generation, SLA severity, acknowledgment | `fraud_alerts` |
| 8 | `investigations` | Case lifecycle, analyst comments, SHA-256 evidence, verified fraud labels | `investigation_cases`, `case_alerts`, `case_comments`, `case_evidence`, `case_status_history`, `fraud_labels` |
| 9 | `machine_learning` | Datasets, training runs, checksummed model registry, deployments, drift reports | `ml_datasets`, `ml_training_runs`, `ml_models`, `ml_model_versions`, `ml_model_metrics`, `ml_model_deployments`, `ml_predictions`, `ml_drift_reports` |
| 10 | `analytics` | Executive KPIs, per-currency financial volume/exposure/loss, channel & trend rollups | Read projections over `transactions`, `risk_assessments`, `fraud_alerts`, `investigation_cases` |
| 11 | `reporting` | Async/sync CSV & PDF (ReportLab) compliance report generation & signed download | `reports` |
| 12 | `notifications` | Multi-channel alert notification dispatch & delivery status | `notifications` |
| 13 | `integrations` | Payment provider catalog, Paystack Test Mode config & deduplicated webhook intake | `payment_providers`, `organization_integrations`, `webhook_events` |
| 14 | `simulation` | Controlled sandbox synthetic fraud wave launcher & run tracking | `simulation_runs` |
| 15 | `audit` | Append-only SHA-256 hash-chained audit logs & chain integrity verification | `audit_logs` |
