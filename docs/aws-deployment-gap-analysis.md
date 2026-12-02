# FinGuard AI — AWS Sandbox Deployment Gap Analysis & 1 GiB Resource Plan

**Scope:** Phase 1 architectural audit of standalone repositories `akintoyesodeinde/finguard-ai-backend` and `akintoyesodeinde/finguard-ai-frontend` for ultra-low-cost deployment onto **1 Amazon EC2 micro instance (`2 vCPU / 1 GiB RAM / x86_64`)** paired with **1 Private Single-AZ Amazon RDS MySQL 8.4 LTS instance (`db.t3.micro`, `20 GiB gp2`)**.

---

## 1. Repository & Architecture Baseline

| Attribute | Backend Repository | Frontend Repository |
|---|---|---|
| Repository | `https://github.com/akintoyesodeinde/finguard-ai-backend` | `https://github.com/akintoyesodeinde/finguard-ai-frontend` |
| Layout | Standalone repository (non-monorepo; owns shared AWS Terraform IaC & deploy scripts) | Standalone repository (non-monorepo; zero duplicate AWS IaC) |
| Runtime | Python 3.13, FastAPI, SQLAlchemy 2.x Async (`asyncmy`), Alembic, XGBoost + IsolationForest + SHAP | React 19, TypeScript, Vite 6, unprivileged Nginx 1.27 static SPA (`port 8080`) |
| Database Schema | 52 tables across 20 ordered Alembic migrations (`0001` → `0020`) on MySQL 8.4 LTS | Stateless SPA; consumes `/api/v1/*` via same-origin Nginx reverse proxy |
| Docker Image | `<dockerhub-user>/finguard-ai-backend:sha-<12>` (`linux/amd64`, baked RDS Global TLS CA bundle & SHA-256 verified ML artifacts) | `<dockerhub-user>/finguard-ai-frontend:sha-<12>` (`linux/amd64`, unprivileged Nginx) |
| CI/CD Workflows | `.github/workflows/backend-ci.yml` + `.github/workflows/backend-cd.yml` | `.github/workflows/frontend-ci.yml` + `.github/workflows/frontend-cd.yml` |
| IAM Deploy Role | `FinGuardAI-Backend-DeploymentRole` (GitHub OIDC scoped strictly to backend repo) | `FinGuardAI-Frontend-DeploymentRole` (GitHub OIDC scoped strictly to frontend repo) |

---

## 2. Empirical Container Resource Profiling (`docker stats`)

Measured directly on the running FinGuard AI local Docker Compose stack before designing the 1 GiB AWS EC2 layout:

| Local Service | Measured Idle RAM | Measured Peak RAM | Measured Idle CPU | AWS 1 GiB EC2 Disposition |
|---|---:|---:|---:|---|
| `finguard-backend` (FastAPI + XGBoost/SHAP, 1 worker) | `31.97 MiB` | `131.30 MiB` (live scoring burst) | `0.56%` | **Retained on EC2** (`mem_limit: 420m`, `--workers 1 --limit-concurrency 25`) |
| `finguard-outbox` (Transactional Outbox Relay) | `29.79 MiB` | `~75.00 MiB` | `8.06%` | **Retained on EC2** in `LIGHTWEIGHT_OUTBOX_DIRECT_MODE=true` (`mem_limit: 160m`) |
| `finguard-redis` (Rate limit, session & velocity cache) | `12.62 MiB` | `32.00 MiB` (`maxmemory`) | `6.19%` | **Retained on EC2** (`mem_limit: 48m`, `--maxmemory 32mb --save ""`) |
| `finguard-frontend` (Unprivileged Nginx SPA) | `1.34 MiB` | `~8.00 MiB` | `0.00%` | **Retained on EC2** (`mem_limit: 32m`) |
| `finguard-nginx` (Same-origin edge reverse proxy) | `1.52 MiB` | `~12.00 MiB` | `0.00%` | **Retained on EC2** (`mem_limit: 48m`) |
| `finguard-mysql` (Local MySQL 8.4) | `58.39 MiB` | `~350+ MiB` | `0.45%` | **Removed from EC2** — replaced by Private Amazon RDS MySQL 8.4 LTS (`db.t3.micro`) |
| `finguard-rabbitmq` (Erlang AMQP broker) | **`299.40 MiB`** | `450+ MiB` | **`116.73%`** | **Removed from EC2** — would cause OOM kills and exhaust EC2 CPU credits |
| `finguard-worker` (Celery prefork worker) | `28.83 MiB` | `~180.00 MiB` | `0.15%` | **Removed from EC2** — replaced by durable RDS `outbox_events` direct processing |
| `keycloak`, `mlflow`, `prometheus`, `grafana`, `mailpit` | `~900+ MiB` combined | `1,500+ MiB` | High | **Omitted from AWS 1 GiB EC2** — kept in local dev `compose.yaml` only |

### 1 GiB EC2 Memory Budget Verification (`infrastructure/deployment/compose.aws.yaml`)

| Layer | Idle Estimate | Active Estimate | Hard Limit (`mem_limit`) |
|---|---:|---:|---:|
| Amazon Linux 2023 OS + Docker daemon + SSM Agent | `~210 MiB` | `~240 MiB` | OS managed |
| `finguard-backend` (1 Uvicorn worker, pre-trained ML loaded read-only) | `~32 MiB` | `~150 MiB` | `420 MiB` |
| `finguard-outbox` (durable RDS direct outbox processor) | `~30 MiB` | `~65 MiB` | `160 MiB` |
| `finguard-redis` (ephemeral LRU cache, no disk persistence) | `~13 MiB` | `~32 MiB` | `48 MiB` |
| `finguard-nginx` (reverse proxy) | `~2 MiB` | `~12 MiB` | `48 MiB` |
| `finguard-frontend` (static SPA) | `~1 MiB` | `~8 MiB` | `32 MiB` |
| **Total Container Footprint** | **`~78 MiB`** | **`~267 MiB`** | **`708 MiB` max** |
| **Total EC2 Footprint (OS + Containers)** | **`~288 MiB`** | **`~507 MiB`** | **Fits in `1,024 MiB` RAM + `1,024 MiB` encrypted swapfile** |

---

## 3. Codebase Adaptations Implemented for AWS Sandbox Readiness

No existing working functionality was removed. All local Docker Compose and CI workflows remain intact while adding AWS-safe production controls:

1. **Structured Amazon RDS Configuration & URL Escaping (`app/core/config.py`):**
   - Added `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_SSL_CA`, `DB_CONNECT_TIMEOUT`, `DB_POOL_TIMEOUT`, and `MIGRATION_DATABASE_URL`.
   - Automatically synthesizes percent-encoded `mysql+asyncmy://` and `mysql+pymysql://` URLs from structured SSM environment parameters so passwords containing special characters (`@`, `:`, `/`, `%`, `#`) never corrupt SQLAlchemy DSNs.
2. **Verified TLS 1.2/1.3 Enforcement Against RDS (`app/core/database.py`, `migrations/env.py`, `Dockerfile`):**
   - Baked official Amazon RDS Global CA Bundle (`/etc/ssl/certs/rds-global-bundle.pem`) into the backend Docker image and EC2 bootstrap script.
   - `build_db_connect_args()` creates a strict `ssl.SSLContext` (`verify_mode = CERT_REQUIRED`, `check_hostname = True`) and fails closed (`FileNotFoundError`) if `DB_SSL_CA` points to a missing file.
   - Wired identically into Alembic `migrations/env.py` so every `alembic upgrade head` run against Amazon RDS MySQL 8.4 enforces verified TLS (matching the RDS parameter group `require_secure_transport = 1`) and supports dedicated migration credentials (`MIGRATION_DB_USER` / `MIGRATION_DB_PASSWORD`).
3. **Durable RDS-Backed Lightweight Outbox Direct Mode (`app/workers/outbox_publisher.py`):**
   - Added `LIGHTWEIGHT_OUTBOX_DIRECT_MODE=true` (enabled in `compose.aws.yaml`, `false` locally so RabbitMQ + Celery remain active for local full-stack development).
   - Claims unpublished rows in `outbox_events` with `FOR UPDATE SKIP LOCKED`, dispatches `_handle_domain_event_async` guarded by RDS `processed_events` idempotency keys, and bounds retries with `OUTBOX_MAX_ATTEMPTS`.
4. **1 GiB Memory Guard for Online ML Training (`app/modules/machine_learning/presentation/router.py`):**
   - Added `DISABLE_RUNTIME_ML_TRAINING=true` (enabled in `compose.aws.yaml`, `false` locally) returning `HTTP 409 Conflict` on `POST /api/v1/ml/training-runs` so an accidental training request cannot OOM-kill live fraud scoring on a 1 GiB EC2 micro instance.

---

## 4. Feature Support Matrix (1 GiB EC2 Micro + Private RDS `db.t3.micro`)

| Feature / Capability | AWS 1 GiB Status | Operational Behavior & Constraints |
|---|---|---|
| Authentication, `HttpOnly` Sessions, TOTP MFA, CSRF, 9-Role RBAC | **Fully Supported** | Local sandbox session auth + MFA runs identically with zero external IdP cost. |
| Multi-Tenant Isolation, Maker-Checker Approvals & SHA-256 Hash-Chained Audit Logs | **Fully Supported** | Enforced in FastAPI services and Amazon RDS MySQL 8.4 `CHECK` constraints. |
| Real-Time Hybrid Fraud Scoring (XGBoost + IsolationForest + Rules + SHAP) | **Fully Supported** | Pre-trained SHA-256 verified artifacts loaded read-only at startup (`~131 MiB` peak). |
| Transactions Explorer, Bulk CSV Upload, Fraud Alerts & Investigation Cases | **Fully Supported** | Persisted in Private Amazon RDS MySQL 8.4; case evidence stored in private encrypted S3. |
| Declarative Fraud Rule Builder, Dry-Run Testing & Risk Policy Simulator | **Fully Supported** | Runs in-process with zero extra container overhead. |
| Model Registry, Evaluation Metrics, Drift Monitoring (PSI/KS) & Compliance PDF/CSV Reports | **Fully Supported** | Uses pre-computed artifacts & RDS data; generated reports saved to private S3. |
| Paystack Test Mode Webhooks (HMAC-SHA512 + Deduplication) | **Fully Supported** | Live `sk_live_*`/`pk_live_*` keys strictly fail closed. |
| Asynchronous Domain Event Processing (`outbox_events` → `processed_events`) | **Supported (Lightweight Mode)** | Processed durably by `finguard-outbox` directly against RDS without RabbitMQ/Celery (`~30 MiB` vs `~330 MiB`). |
| Concurrency & Throughput | **Resource-Constrained** | Capped at 1 Uvicorn worker, `--limit-concurrency 25`, `DB_POOL_SIZE=3`, `DB_MAX_OVERFLOW=2`, `Redis maxmemory=32mb` to protect 1 GiB RAM and EC2 Standard CPU credits. |
| Bulk Sandbox Seeding (`seed_sandbox.py`) | **Resource-Constrained** | Use `--profile light` (5,000 transactions) in AWS sandbox to keep RDS CPU baseline < 10% and storage well within `20 GiB`. |
| Online Model Retraining (`POST /api/v1/ml/training-runs`) | **Disabled on 1 GiB EC2** | Guarded via `DISABLE_RUNTIME_ML_TRAINING=true` to prevent OOM; train models in GitHub Actions or local workstation and promote SHA-256 verified artifacts via Docker image release. |
| Local Keycloak, MLflow Server, Prometheus, Grafana, RabbitMQ, Mailpit | **Omitted from AWS EC2** | Preserved in local `compose.yaml`; omitted on AWS to avoid > 1 GiB RAM exhaustion and zero paid AWS monitoring/broker fees. |
| Multi-AZ High Availability, Auto Scaling, Load Balancers, NAT Gateways | **Omitted (Budget Constraint)** | Single-AZ EC2 + Single-AZ private RDS keep out-of-pocket spend near USD 0.00. |
