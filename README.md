# FinGuard AI — Backend Platform

**Production-Grade Multi-Tenant Financial Fraud Detection, Explainable Machine Learning & Risk Intelligence Platform**

> [!IMPORTANT]
> **Controlled Sandbox Advisory Mode:** FinGuard AI is a financial risk intelligence platform, never a core banking or payment execution system. It never debits bank accounts, transfers real funds, or accepts live payment credentials (`sk_live_*` / `pk_live_*` keys fail closed at startup and runtime).

---

## Architecture Highlights

- **Clean Architecture Modular Monolith (15 Domains):** Python 3.13 + FastAPI + Pydantic v2 + SQLAlchemy 2.x Async (`asyncmy`) with automated AST boundary tests enforcing zero framework imports in `app/modules/*/domain/`.
- **Authoritative Relational Store (MySQL 8.4 LTS):** 52 domain & operational tables migrated cleanly via 20 ordered Alembic migrations (`0001` → `0020`), using RFC 9562 **UUIDv7 (`BINARY(16)`)** primary keys, **integer minor units (`amount_minor BIGINT`)**, and tenant-first composite indexes.
- **Real-Time Hybrid Risk Scoring Engine:**
  - Standard Hybrid: `0.60 × (ML_prob × 100) + 0.25 × RulesScore + 0.15 × IsolationForestScore`
  - Mandatory Compliance Overrides (`mandatory_override = true` → score `100.00` / `CRITICAL`)
  - Approved ML Fallback (`0.85 × RulesScore + 0.15 × BehavioralBaseline` + `ML_UNAVAILABLE_FALLBACK_ACTIVE`)
- **Explainable Machine Learning (`ml/`):**
  - Strict chronological 70/15/15 splitting (zero temporal leakage), Pandera schema validation, 4 public dataset adapters (`PaySim`, `IEEE-CIS`, `CreditCard`, `BankSim`) + realistic synthetic generator.
  - Real benchmark across **Logistic Regression**, **Random Forest**, **XGBoost** (native `.ubj` artifact + SHA-256 verification), and **Isolation Forest** + **SHAP TreeExplainer** attributions + MLflow 3.18 experiment tracking + continuous PSI/KS feature drift monitoring.
- **Event-Driven Reliability:** Transactional Outbox (`outbox_events`) + Relay (`outbox_publisher.py`) + RabbitMQ + Celery across 8 queues with idempotent consumer guard (`processed_events`).
- **Enterprise Security & Governance:**
  - OIDC Authorization Code + PKCE (`Keycloak 26` locally / `Amazon Cognito` in AWS sandbox), `HttpOnly` server-side sessions, double-submit CSRF (`X-CSRF-Token`), TOTP MFA.
  - 9 RBAC roles, 19 permissions, limited audit scopes, **maker-checker dual control** enforced in both application code and MySQL `CHECK` constraints, **SHA-256 hash-chained `audit_logs`**, and constant-time **HMAC-SHA512** Paystack Test Mode webhooks.
- **Observability & Ultra-Low-Cost AWS Cloud IaC:** Structured JSON logs with secret/PII redaction, OpenTelemetry tracing, Prometheus `/metrics`, pre-provisioned Grafana dashboard (local), and Free-Trial-optimized Terraform IaC (7 modules: VPC + 1 EC2 Launch Template with IMDSv2 & Standard CPU credits + 1 Private Single-AZ Amazon RDS MySQL 8.4 LTS `db.t3.micro` + 3 dedicated least-privilege IAM roles + GitHub OIDC SSM atomic deployment + `USD 0.01 / USD 1 / USD 5` AWS Budgets alerts).

---

## Companion Repository

- **Frontend Repository:** [`finguard-ai-frontend`](https://github.com/akintoyesodeinde/finguard-ai-frontend) (React 19 + TypeScript + Vite + Tailwind CSS + Apache ECharts + OpenAPI-generated types)

---

## Quick Start (Windows PowerShell & Docker Compose)

### 1. Run Full Containerized Stack Locally

```powershell
# Clone both standalone repositories side-by-side (non-monorepo)
git clone https://github.com/akintoyesodeinde/finguard-ai-backend.git
git clone https://github.com/akintoyesodeinde/finguard-ai-frontend.git

Set-Location finguard-ai-backend
Copy-Item .env.example .env

# Build backend + frontend images and start full local stack
docker compose build
docker compose up -d

# Verify health probes through Nginx reverse proxy (http://127.0.0.1:8088)
Invoke-RestMethod http://127.0.0.1:8088/api/v1/health/live
Invoke-RestMethod http://127.0.0.1:8088/api/v1/health/ready
```

| Service | Local URL |
|---|---|
| FinGuard AI Unified Entry (SPA + API via Nginx) | `http://127.0.0.1:8088` |
| FastAPI OpenAPI Docs (Swagger UI) | `http://127.0.0.1:8000/docs` |
| Keycloak OIDC (Local Realm `finguard`) | `http://127.0.0.1:8180` |
| Mailpit Sandbox Email UI | `http://127.0.0.1:8026` |
| MLflow Tracking UI | `http://127.0.0.1:5000` |
| Prometheus / Grafana | `http://127.0.0.1:9090` / `http://127.0.0.1:3001` |

### 2. Local Python Development, Migrations, Training & Seeding

```powershell
# Install locked Python 3.13 dependencies
uv sync --frozen --dev

# Start internal infrastructure with loopback dev ports (MySQL :3307, Redis :6380, RabbitMQ :5673)
docker compose -f compose.yaml -f compose.dev-ports.yaml up -d mysql redis rabbitmq mailpit

# Apply all 20 Alembic migrations from empty MySQL 8.4 database
.\.venv\Scripts\alembic.exe upgrade head

# Train & benchmark all 4 ML models (produces SHA-256 verified artifacts in ml/artifacts/)
.\.venv\Scripts\python.exe scripts\train_models.py --rows 15000 --seed 42

# Seed realistic multi-tenant sandbox data
# Light profile (5,000 scored transactions) for fast workstation demo:
.\.venv\Scripts\python.exe scripts\seed_sandbox.py --profile light
# Full enterprise showcase profile (100,000 transactions):
# .\.venv\Scripts\python.exe scripts\seed_sandbox.py --profile full

# Export canonical OpenAPI 3.1 contract (72 paths)
.\.venv\Scripts\python.exe scripts\export_openapi.py
```

Generated demo credentials are written strictly to gitignored `local_storage/sandbox_demo_credentials.json`.

### 3. Quality Gates, Security Scans & Backup/Restore Drills

```powershell
# Lint, typecheck, SAST & dependency audit
.\.venv\Scripts\ruff.exe check app ml tests scripts
.\.venv\Scripts\mypy.exe app ml
.\.venv\Scripts\bandit.exe -r app ml -ll -q
.\.venv\Scripts\pip-audit.exe

# Run full unit, contract, ML & MySQL 8.4 integration test suite
.\.venv\Scripts\pytest.exe -v --cov=app --cov=ml

# Consistent MySQL 8.4 backup & verified restore drill
.\.venv\Scripts\python.exe scripts\backup_mysql.py --docker-container finguard-mysql
.\.venv\Scripts\python.exe scripts\restore_mysql.py --backup-file <path-to-.sql.gz> --target-db finguard_ai_restore_verify

# Offline Terraform IaC format & validation (never provisions without explicit plan/apply)
terraform fmt -check -recursive infrastructure/terraform
Set-Location infrastructure\terraform\environments\sandbox
terraform init -backend=false
terraform validate
```

---

## Documentation Index

- **Architecture (C4, ERD, Scoring, ML & AWS):**
  - [C4 L1 System Context](docs/architecture/system-context.md)
  - [C4 L2 Container Architecture](docs/architecture/container-architecture.md)
  - [C4 L3 Clean Architecture Components](docs/architecture/component-architecture.md)
  - [MySQL 8.4 ERD & 20-Migration Sequence](docs/architecture/database-design.md)
  - [Hybrid Risk Scoring & Outbox Sequence](docs/architecture/fraud-engine.md)
  - [ML Lifecycle & State Machines](docs/architecture/ml-architecture.md)
  - [AWS Sandbox Deployment & Cost Governance](docs/architecture/aws-deployment.md)
- **AWS Free Trial Deployment, Eligibility & Teardown:**
  - [AWS 1 GiB Deployment Gap Analysis & Feature Matrix](docs/aws-deployment-gap-analysis.md)
  - [AWS Free Trial / Free Tier Eligibility (`t3a.micro` vs `t3.micro` & RDS `gp2`)](docs/aws-free-tier-eligibility.md)
  - [AWS Itemized Cost Estimation & Hidden-Charge Audit](docs/aws-cost-estimation.md)
  - [AWS Safe Pause & Full Resource Teardown Runbook](docs/aws-resource-cleanup.md)
- **Split CI/CD Workflows (GitHub OIDC + Docker Hub):**
  - `.github/workflows/backend-ci.yml` (lint, mypy, bandit, MySQL 8.4 tests, Terraform/Compose validation, Trivy scan & Docker Hub publish)
  - `.github/workflows/backend-cd.yml` (OIDC `FinGuardAI-Backend-DeploymentRole` → SSM atomic deploy, RDS TLS Alembic migration & rollback)
- **Security & Governance:**
  - [STRIDE Threat Model](docs/security/threat-model.md)
  - [9-Role RBAC & Maker-Checker Matrix](docs/security/authorization-matrix.md)
  - [Multi-Tenant Isolation Standard](docs/security/tenant-isolation.md)
- **Machine Learning Cards:**
  - [Dataset Card](docs/ml/dataset-card.md) · [Model Card (`xgboost-v1.0.0`)](docs/ml/model-card.md) · [Holdout Evaluation Report](docs/ml/evaluation-report.md) · [Feature Definitions](docs/ml/feature-definitions.md)
- **Operational Runbooks:**
  - [Deployment](docs/runbooks/deployment.md) · [Rollback](docs/runbooks/rollback.md) · [Incident Response](docs/runbooks/incident-response.md) · [Disaster Recovery & AWS Teardown](docs/runbooks/disaster-recovery.md)
- **Traceability & Decisions:**
  - [Requirements Traceability Matrix](docs/requirements-traceability-matrix.md) · [Implementation Gap Analysis](docs/implementation-gap-analysis.md) · [Technology Compatibility](docs/technology-compatibility.md) · [ADR-001 through ADR-020](docs/adr/)
