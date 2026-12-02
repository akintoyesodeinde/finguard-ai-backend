# FinGuard AI — Master Implementation Plan (Phase 0)

**Document Version:** 1.0  
**Date:** 2026-11-24  
**Execution Scope:** Local full-stack development, ML training & evaluation, automated verification, Docker containerization, GitHub CI/CD preparation, and Terraform AWS sandbox planning.  
**Hard Stop Boundary:** Live AWS provisioning (`terraform apply`) is **strictly blocked** until explicit user approval of the generated Terraform plan and cost report.

---

## 1. Repository & Workspace Architecture (Non-Monorepo)

```text
C:\Users\LENOVO\FinguardAI\            # Parent workspace (NOT a Git repo)
├── finguard-ai-backend\               # Independent Git repo (main)
│   ├── .git\
│   ├── app\                           # Clean Architecture modular monolith (15 modules)
│   ├── ml\                            # Reproducible ML pipeline, datasets, evaluation, SHAP
│   ├── migrations\                    # Ordered Alembic revisions 0001..0020
│   ├── tests\                         # unit, integration (MySQL 8.4), contract, security, ml, performance
│   ├── infrastructure\                # terraform (7 modules + sandbox), ec2 user-data.sh, deployment scripts
│   ├── docs\                          # architecture, security, ml, runbooks, adr (001..020), phase-0 docs
│   ├── scripts\                       # synthetic generator, seed/reset, backup/restore, openapi export
│   ├── .github\workflows\             # Independent backend CI/CD pipeline
│   ├── Dockerfile
│   ├── compose.yaml                   # Core + demo + observability profiles
│   ├── pyproject.toml & uv.lock
│   └── README.md
│
└── finguard-ai-frontend\              # Independent Git repo (main)
    ├── .git\
    ├── src\                           # React 19 + TypeScript + Vite + Tailwind + shadcn/ui + ECharts
    ├── tests\                         # Vitest unit & React Testing Library component tests
    ├── e2e\                           # Playwright full workflow tests
    ├── .github\workflows\             # Independent frontend CI/CD pipeline
    ├── Dockerfile & nginx.conf
    ├── package.json & pnpm-lock.yaml
    └── README.md
```

---

## 2. Ordered Milestone Roadmap, Dependencies & Completion Gates

| Milestone | Scope & Key Deliverables | Dependencies | Mandatory Completion Gate |
|---|---|---|---|
| **M0** | Workspace inspection, toolchain audit, compatibility matrix, gap analysis, RTM, implementation plan, independent Git repo init | None | All 5 Phase 0 docs written; user reviews plan & confirms blueprint status |
| **M1** | Repository scaffolding, `pyproject.toml`/`uv.lock` (Python 3.13), `package.json`/`pnpm-lock.yaml` (Node 24 / React 19), FastAPI skeleton + `/health/live`, React shell, Dockerfiles & Compose (`mysql`, `redis`, `rabbitmq`, `keycloak`, `mailpit`, `nginx`) | M0 | `uv sync`, `pnpm install`, `docker compose config`, both apps boot cleanly |
| **M2** | MySQL 8.4 LTS schema & ordered Alembic migrations `0001`–`0020`, Clean Architecture Identity/Organizations/RBAC/Tenancy modules, backend-mediated OIDC+PKCE (Keycloak realm), `HttpOnly` sessions, MFA, CSRF, API clients, 9 roles, maker-checker | M1 | `alembic upgrade head` passes on empty MySQL 8.4; RBAC & cross-tenant isolation tests pass (0 leaks) |
| **M3** | Customers, devices, beneficiaries, real-time `POST /api/v1/transactions`, bulk CSV import, legal state transitions (`RECEIVED`→`SCORING`→`SCORED`/`SCORING_FAILED`), status history, DB-backed idempotency (`409` payload mismatch, concurrency-safe deduplication) | M2 | Concurrent duplicate transaction tests pass (0 duplicate commits); `EXPLAIN` validates core indexes |
| **M4** | Configurable declarative fraud detection rules engine (15+ versioned rules across all 10 categories), rule testing sandbox, approval-gated rule publishing, deterministic evaluation history | M3 | Deterministic rule unit & DB integration tests pass; zero arbitrary code execution paths |
| **M5** | Shared training/inference feature engineering pipeline (12+ time-aware point-in-time features), Pandera dataset schemas, deterministic synthetic generator (`light` & `full` 100k profiles) + benchmark dataset adapters, actual ML training (Logistic Regression, Random Forest, XGBoost, Isolation Forest), chronological splits, calibration, SHA-256 artifact registry, MLflow tracking, SHAP explanations, drift calculator | M3, M4 | Real trained model artifacts saved & verified; reproducible evaluation report generated with actual metrics (Precision, Recall, F1, PR-AUC, ROC-AUC, FPR, Brier, confusion matrix, latency) |
| **M6** | Hybrid risk scoring engine (`0.60*ML + 0.25*Rules + 0.15*Anomaly` + configurable policy versions + mandatory overrides + approved fallback), versioned risk assessments & rescoring, 13 domain events, transactional outbox publisher, RabbitMQ + Celery 8 queues, idempotent consumers, DLQ, Redis tenant-namespaced caching | M4, M5 | Risk decisions & outbox events persist atomically; duplicate delivery & dependency failure tests pass |
| **M7** | Automatic fraud alert generation/deduplication/acknowledgement, full investigation case lifecycle (`OPEN`→`ASSIGNED`→`INVESTIGATING`→`PENDING_REVIEW`→`CONFIRMED`/`DISMISSED`/`ESCALATED`), comments, private S3/local evidence with SHA-256 verification, verified fraud label approval workflow, tamper-evident hash-chained audit logs, CSV/PDF background reporting, Mailpit + in-app notifications | M6 | Full investigation lifecycle, evidence integrity, maker-checker resolution, and audit tests pass |
| **M8** | `PaymentEventProvider` protocol, Paystack Test Mode adapter (HMAC-SHA512 raw body, constant-time verify, `sk_test_*` guard, duplicate webhook prevention, normalization), internal transaction simulation laboratory (`POST/GET/cancel /simulations`) | M6, M7 | Webhook signature, replay/dedup, and simulation lifecycle tests pass |
| **M9** | Canonical OpenAPI export & frontend TypeScript contract generation (`openapi-typescript`), full React 19 enterprise dashboard: all 20 mandatory pages, Deep Navy/Blue design system, light/dark modes, Apache ECharts visualizations (per-currency monetary KPIs), risk scoring simulator & model evaluation simulator, real backend API integration | M7, M8 | All 20 pages functional against live FastAPI + MySQL; loading/empty/error/permission states verified; zero hardcoded fake metrics |
| **M10** | Security hardening (CSP/headers, rate limiting, CSRF, secret scanning), STRIDE threat model & security docs, structured logging + correlation IDs, OpenTelemetry tracing, Prometheus app & ML metrics, Grafana dashboards, fault-injection resilience tests | M9 | Ruff, Mypy, Bandit, pip-audit, ESLint, `tsc`, Trivy, Gitleaks checks pass; critical/high exploitable issues resolved |
| **M11** | Full automated test pyramid: backend unit + MySQL/Redis/RabbitMQ Testcontainers integration + OpenAPI contract + ML/Pandera + security/cross-tenant + fault-injection + frontend Vitest/RTL + Playwright E2E full workflow + k6/Locust performance benchmarks | M10 | Coverage >=80% backend / >=90% critical domain; zero cross-tenant leaks; zero duplicate commits; E2E green; real benchmark metrics recorded |
| **M12** | Build both production Docker images (`finguard-ai-backend`, `finguard-ai-frontend`), run complete local Docker Compose stack, execute Alembic migrations, seed demo dataset & 6 demo users, verify live frontend ↔ backend ↔ worker ↔ MySQL/Redis/RabbitMQ end-to-end, test MySQL logical backup & restore drill | M11 | Containers healthy, live URLs verified, backup restoration evidence recorded |
| **M13** | Independent GitHub Actions workflows (backend & frontend) with SHA-pinned actions, security scans, Docker Hub publish, AWS GitHub OIDC (`id-token: write`), SSM deployment with shared server-side lock & rollback; verify/prepare separate GitHub repositories | M12 | Workflow syntax & local lint checks pass; repos cleanly committed on `main` |
| **M14** | Terraform IaC (7 modules + `sandbox` env), EC2 Launch Template + EC2 instance + idempotent `user-data.sh`, Windows PowerShell AWS SSO/STS guide, future multi-AZ production doc, `terraform fmt/validate` (+ `plan` once AWS profile authorized) & final AWS cost report | M13 | `terraform fmt -check` & `terraform validate` pass; plan & cost report presented for explicit user approval |
| **M15** | **GATED — REQUIRES EXPLICIT USER APPROVAL:** Authorized `terraform apply`, AWS SSM deployment, migrations, health & smoke tests | User Approval + M14 | Never executed without explicit user go-ahead |
| **M16** | Complete C4 + ERD + sequence + ML + AWS + DR Mermaid docs, ADR-001..ADR-020, Dataset Card, Model Card, Evaluation Report, 4 operational runbooks, both comprehensive READMEs, final 35-section Delivery Report & portfolio demo guide | M12–M14 | All 33 deliverables traced with evidence; honest status for every acceptance criterion |

---

## 3. Database Migration Ordering Plan (`0001`–`0020`)

All primary keys use **UUIDv7 stored as `BINARY(16)`**, monetary values use **`BIGINT` minor units** with `CHECK (amount_minor > 0)`, risk scores use **`DECIMAL(5,2)`** with `CHECK (risk_score BETWEEN 0 AND 100)`, probabilities use **`DECIMAL(9,8)`**, engine **InnoDB**, charset **`utf8mb4`**, timezone **UTC**, isolation **`READ COMMITTED`**.

| Rev | Scope | Key Tables & FK Dependency Notes |
|---|---|---|
| `0001` | Organizations & identity | `organizations`, `users` |
| `0002` | Roles, permissions & memberships | `roles`, `permissions`, `role_permissions`, `organization_memberships`, `membership_roles` |
| `0003` | API clients & sessions | `api_clients`, `user_sessions` |
| `0004` | Customers & behavioral profiles | `customers`, `customer_profiles` |
| `0005` | Devices & beneficiaries | `customer_devices`, `beneficiaries` |
| `0006` | Transactions & metadata | `transactions` (incl. `provider_code`, `external_reference`, `occurred_at`), `transaction_metadata`, `transaction_features` |
| `0007` | Idempotency & transaction history | `idempotency_keys` (`api_client_id`, `idempotency_key`, `request_hash`, `response_json`), `transaction_status_history` |
| `0008` | Fraud rules & rule versions | `fraud_rules`, `fraud_rule_versions`, `rule_evaluations` |
| `0009` | Risk policies, assessments & approvals | `risk_policies`, `risk_policy_versions`, `risk_assessments` (`model_version_id` FK added in `0010`), `risk_decisions`, `approval_requests` (maker-checker) |
| `0010` | Machine learning registry | `ml_datasets`, `ml_training_runs`, `ml_models`, `ml_model_versions`, `ml_model_metrics`, `ml_model_deployments`, `ml_drift_reports` + FK `risk_assessments.model_version_id -> ml_model_versions.id` |
| `0011` | Predictions & risk factors | `ml_predictions`, `risk_factors` |
| `0012` | Fraud alerts | `fraud_alerts` |
| `0013` | Investigation cases & evidence | `investigation_cases`, `case_alerts`, `case_comments`, `case_evidence`, `case_status_history` |
| `0014` | Provider events & webhooks | `payment_providers`, `organization_integrations`, `provider_events`, `webhook_deliveries` |
| `0015` | Transactional outbox | `outbox_events`, `processed_events` |
| `0016` | Notifications & reporting | `notifications`, `report_jobs` |
| `0017` | Audit logs | `audit_logs` (hash-chained `previous_hash` + `event_hash`) |
| `0018` | Simulation & fraud labels | `simulation_runs`, `fraud_labels` |
| `0019` | Composite indexes & constraints | All mandatory `UNIQUE` constraints, tenant-scoped composite indexes for analytics/queues/history, `CHECK` constraints |
| `0020` | Initial reference data | 9 system roles, canonical permission codes & role-permission mappings, Paystack Test Mode & Internal Simulator provider records |

---

## 4. Local Workstation Port & Resource Allocation Strategy

To respect the workstation's current constraints (15.89 GB total RAM, active `ajohq-*` containers holding `8080`, `6379`, `1025`, `8025`, `5433`) and Section 27 security requirements:

| Service | Container Port | Host Loopback Binding | Docker Profile | Memory Cap (Local) |
|---|---|---|---|---|
| `nginx` (reverse proxy) | `80` | `127.0.0.1:8088` | Default (`core`) | `128m` |
| `finguard-frontend` | `8080` (unprivileged) | `127.0.0.1:3000` (optional direct) | Default (`core`) | `128m` |
| `finguard-backend` | `8000` | `127.0.0.1:8000` | Default (`core`) | `768m` |
| `finguard-worker` | — | None | Default (`core`) | `512m` |
| `finguard-outbox` | — | None | Default (`core`) | `256m` |
| `finguard-migrations` | — | None (one-shot init) | Default (`core`) | `256m` |
| `mysql` (8.4 LTS) | `3306` | **None (internal only)** | Default (`core`) | `1024m` |
| `redis` (7.4) | `6379` | **None (internal only)** | Default (`core`) | `256m` |
| `rabbitmq` | `5672` / `15672` | **None (internal only)** | Default (`core`) | `384m` |
| `keycloak` | `8080` | `127.0.0.1:8180` | Default (`core`) | `768m` |
| `mailpit` | `1025` / `8025` | `127.0.0.1:8026` (UI only) | Default (`core`) | `128m` |
| `finguard-training-worker` | — | None | `training` | `1536m` |
| `mlflow` | `5000` | `127.0.0.1:5000` | `mlflow` | `512m` |
| `prometheus` | `9090` | `127.0.0.1:9090` | `observability` | `384m` |
| `grafana` | `3000` | `127.0.0.1:3001` | `observability` | `384m` |

---

## 5. Preliminary AWS Sandbox Cost Estimate (`us-east-1`)

> **Important Notice:** Figures below are grounded in current official AWS `us-east-1` On-Demand pricing (verified 2026-11-24). Exact live pricing should be re-confirmed in the AWS Pricing Calculator immediately prior to approval. **AWS Budget alerts provide notifications only — they do not automatically terminate or cap spending.** No AWS resources will be provisioned until explicit approval in Milestone M15.

| Resource | Configuration | Unit Rate (`us-east-1`) | Baseline `t3.large` (24/7) | Lightweight `t3.medium` (24/7) | Part-Time Demo `t3.large` (4 hrs/day)* |
|---|---|---|---|---|---|
| EC2 Compute (Linux On-Demand) | 1x `t3.large` (2 vCPU, 8 GiB) or `t3.medium` (2 vCPU, 4 GiB) | `\$0.0832/hr` / `\$0.0416/hr` | \$60.74 | \$30.37 | \$10.12 |
| EBS Root + Data Volume (`gp3`) | 40 GB encrypted `gp3` (3,000 IOPS, 125 MB/s included) | `\$0.08/GB-mo` | \$3.20 | \$3.20 | \$3.20 |
| EBS Daily Snapshots (7-day retention) | ~15–25 GB incremental compressed | `\$0.05/GB-mo` | ~\$1.00 | ~\$1.00 | ~\$1.00 |
| Public IPv4 Address (1 Elastic IP / Public IP) | Attached to instance | `\$0.005/hr` | \$3.65 | \$3.65 | \$3.65 |
| Amazon S3 Standard | ~10 GB (backups, model artifacts, evidence, reports) | `\$0.023/GB-mo` | \$0.23 | \$0.23 | \$0.23 |
| Amazon CloudWatch Logs | <5 GB ingestion/storage per month | Free tier (5 GB/mo); `\$0.50/GB` above | \$0.00 (up to ~\$2.50 if 10 GB) | \$0.00 | \$0.00 |
| Amazon Cognito (Essentials Tier) | <10,000 MAUs (portfolio sandbox: ~15 demo users) | Free tier (first 10,000 MAUs) | \$0.00 | \$0.00 | \$0.00 |
| AWS Systems Manager (SSM) | Session Manager & Standard Parameter Store | Free (standard tier) | \$0.00 | \$0.00 | \$0.00 |
| Data Transfer Out to Internet | <100 GB/month | Free tier (first 100 GB/mo); `\$0.09/GB` above | \$0.00 | \$0.00 | \$0.00 |
| T3 Unlimited CPU Credits (risk item) | Only billed if 24h avg CPU exceeds baseline (30% `t3.large`, 20% `t3.medium`) | `\$0.05/vCPU-hr` surplus | \$0.00 nominal (set `standard` credit spec or schedule training off-peak) | \$0.00–\$10.00 risk under burst | \$0.00 |
| **Estimated Monthly Total** | | | **~\$68.82 – \$71.50 / mo** | **~\$38.45 – \$48.50 / mo** | **~\$18.20 / mo** |

*\*Part-time demo estimate assumes stopping the EC2 instance when not demonstrating (compute billing pauses while stopped; EBS volume, snapshots, and allocated Elastic IP still bill 24/7).*

### `t3.large` vs `t3.medium` Recommendation
- **`t3.large` (8 GiB RAM) is recommended** as the sandbox baseline because MySQL 8.4 + Redis + RabbitMQ + FastAPI + Celery worker + Outbox + Nginx + ML inference (XGBoost/SHAP) comfortably fits in ~3.5–5.5 GiB without swap thrashing.
- **`t3.medium` (4 GiB RAM)** is feasible **only** with the lightweight profile (no local Keycloak — using Cognito; no MLflow/Prometheus/Grafana containers; strict container memory caps; offline/scheduled model training). Terraform will expose `var.instance_type` defaulting to `t3.large` with documented override to `t3.medium`.
