# FinGuard AI — Implementation Gap Analysis (Phase 0)

**Document Version:** 1.0  
**Inspection Date:** 2026-11-24  
**Workspace Root:** `C:\Users\LENOVO\FinguardAI`  
**Implementation Status:** Greenfield (zero pre-existing application source files, migrations, ML artifacts, or FinGuard containers)

---

## 1. Executive Summary of Workspace Inspection

An exhaustive inspection of `C:\Users\LENOVO\FinguardAI`, local Git configuration, installed development runtimes, Docker Desktop state, GitHub remote availability, and AWS CLI profiles yielded the following findings:

1. **Greenfield Workspace:** `C:\Users\LENOVO\FinguardAI` was completely empty prior to Phase 0 initialization. No existing backend, frontend, migration, or infrastructure source code existed to preserve or refactor.
2. **Independent Repository Initialization Completed:** Per Section 7 (no monorepo), two independent Git repositories were initialized on branch `main`:
   - `C:\Users\LENOVO\FinguardAI\finguard-ai-backend` (`.git` initialized)
   - `C:\Users\LENOVO\FinguardAI\finguard-ai-frontend` (`.git` initialized)
   - The parent directory `C:\Users\LENOVO\FinguardAI` does **not** contain a `.git` repository.
3. **Missing Standalone Blueprint Document (Clarification Required):**
   - Section 2 references an uploaded `FinGuardAI_Architecture_Blueprint.md` as the authoritative source of truth.
   - Neither `FinGuardAI_Architecture_Blueprint.md` nor `FinGuardAI_Master_Implementation_Prompt.md` was found in `C:\Users\LENOVO\FinguardAI`, `%USERPROFILE%`, `Downloads`, `Documents`, `Desktop`, or `Projects`.
   - **Interim Resolution:** The 37-section Master Implementation Prompt provides full specifications across all 33 architectural deliverables and is used as the authoritative baseline for Phase 0 planning. If an extended standalone blueprint file exists elsewhere, it should be placed in the workspace before Milestone M1 begins so any extra columns, rules, or contracts are incorporated without rework.
4. **GitHub Remotes Do Not Yet Exist:**
   - Verified via `git ls-remote`: neither `https://github.com/akintoyesodeinde/finguard-ai-backend.git` nor `https://github.com/akintoyesodeinde/finguard-ai-frontend.git` currently exists.
   - `gh` CLI (`2.97.0`) is authenticated as `akintoyesodeinde` with `repo` and `workflow` scopes, enabling repository creation on user confirmation (no remote configured or created prematurely).
5. **Workstation Resource & Port Contention Findings:**
   - Host hardware: **15.89 GB RAM** (**0.48 GB free** at inspection time), **4 logical CPUs**, **47.43 GB free disk** on `C:`.
   - Unrelated Docker containers (`ajohq-*`) are actively running or paused on Docker Desktop and currently bind host ports `127.0.0.1:8080`, `0.0.0.0:6379`, `0.0.0.0:1025`, `0.0.0.0:8025`, and `0.0.0.0:5433`.
   - **Operational Action:** Do **not** alter or stop the user's `ajohq-*` containers. Configure FinGuard AI Docker Compose so MySQL (`3306`), Redis (`6379`), and RabbitMQ (`5672`/`15672`) stay strictly internal to the FinGuard Docker bridge network (satisfying Section 27 security rules while avoiding port conflicts), and bind local developer web ports to non-conflicting loopback ports (`127.0.0.1:8000` API, `127.0.0.1:3000` / `127.0.0.1:8088` frontend/proxy, `127.0.0.1:8180` Keycloak, `127.0.0.1:8026` Mailpit UI, `127.0.0.1:5000` MLflow).
   - Provide a **lightweight workstation Compose profile** (`dev`) alongside the **full demonstration profile** (`demo` / `observability`) and a configurable synthetic dataset profile (`light` vs `full` 100,000 transactions) so local verification succeeds reliably even under tight RAM.

---

## 2. Installed Toolchain & Environment Audit

| Tool / Runtime | Required Baseline | Detected State | Gap / Action Required |
|---|---|---|---|
| Python 3.13 | Python 3.13 | `Astral/CPython 3.13.18` installed (`py -V:Astral/CPython3.13.18`); system default `python` is `3.14.6` | Pin `requires-python = ">=3.13,<3.14"` and `.python-version` (`3.13`) so `uv` uses CPython 3.13.18, never 3.14. |
| `uv` | Latest pinned | `uv 0.13.6` installed at `C:\Users\LENOVO\AppData\Roaming\Python\Python314\Scripts\uv.exe` (not on default `PATH`) | Invoke via full path or prepend Scripts directory to session `PATH`; document PATH addition in backend `README.md`. |
| Node.js | Node.js 24 | `v24.18.0` (`C:\Program Files\nodejs\node.exe`) | Ready. |
| `pnpm` | Locked pnpm | Not directly on `PATH`; `corepack 0.35.0` is installed (`C:\Program Files\nodejs\corepack.cmd`) | Activate pinned `pnpm` via `corepack enable` / `corepack prepare pnpm@10 --activate` (or user-scope npm install if elevation needed) in M1. |
| Git | Git | `2.55.0.windows.2` (`akintoyesodeinde`, `akintoyesodeinde777@gmail.com`) | Ready. |
| Docker Engine & Compose | Docker + Compose | Docker `29.9.3`, Docker Compose `v5.7.0`, Desktop Linux engine active | Ready; zero `finguard*` containers/images exist. Mind RAM (0.48 GB free). |
| Terraform | Terraform | `v1.15.8` (`windows_amd64`) | Ready for `fmt`, `validate`, and `plan` (no `apply` before approval). |
| AWS CLI | AWS CLI v2 | `aws-cli/2.36.17` | Installed; existing profiles (`ajohq-*`, `default`, `akademia-deploy`, `stockexchange-admin`) do **not** include `finguard-sandbox`. User must configure/confirm target AWS account before any `terraform plan` against live AWS. |
| GitHub CLI (`gh`) | Optional helper | `gh 2.97.0`, authenticated as `akintoyesodeinde` | Ready for repo creation upon approval. |
| Paystack Test Mode Credentials | Sandbox secret key | Not present in workspace | Implement full Paystack Test Mode adapter + HMAC-SHA512 webhook verification + mocked & contract tests; mark live sandbox API round-trip as awaiting test credentials unless provided. |
| Docker Hub Credentials | Scoped PAT (CI/CD only) | Not present in workspace | Implement full GitHub Actions Docker Hub publish steps using `DOCKERHUB_USERNAME` / `DOCKERHUB_TOKEN` environment secrets; never commit tokens. |

---

## 3. Architectural Discrepancies & Schema Inconsistencies Identified

Per Section 2 ("Where the uploaded blueprint contains inconsistent table definitions, incomplete API specifications or implementation dependencies that require clarification, document the discrepancy, propose a resolution and record it in an Architecture Decision Record"), the following discrepancies in the master specification have been identified upfront and will be formally captured in ADRs:

| ID | Area | Discrepancy in Specification | Proposed Resolution | Target ADR |
|---|---|---|---|---|
| DISC-01 | `idempotency_keys` columns | Section 9.2 lists `(organization_id, client_id, key, request_hash, response)` while Section 9.3 enforces `UNIQUE (organization_id, api_client_id, idempotency_key)`. | Standardize DDL on `api_client_id` (FK to `api_clients.id`) and `idempotency_key` (`VARCHAR(128)`), plus `request_hash` (`CHAR(64)` SHA-256), `status`, `http_status_code`, `response_json`, `transaction_id`, `expires_at`, `created_at`, `updated_at`. | ADR-008 |
| DISC-02 | `transactions` & `provider_events` unique keys | Section 9.3 requires `UNIQUE (organization_id, provider_code, external_reference)` on `transactions` and `UNIQUE (organization_id, provider_code, provider_event_id)` on `provider_events`, but `provider_code` was omitted from the minimal core column summaries in Section 9.2. | Include `provider_code VARCHAR(64) NOT NULL` on both `transactions` and `provider_events`, plus `external_reference`, `transaction_type`, `occurred_at`, `ingested_at` on `transactions`. | ADR-003, ADR-008 |
| DISC-03 | Migration FK dependency (`0009` → `0010`) | Migration `0009` creates `risk_assessments` with `model_version_id`, while `ml_model_versions` is created in Migration `0010`. | Create `risk_assessments.model_version_id BINARY(16) NULL` in `0009` (nullable to support approved rules-only fallback when ML is unavailable), then add `FOREIGN KEY (model_version_id) REFERENCES ml_model_versions(id)` in `0010` (and enforce composite indexes/constraints in `0019`). | ADR-004, ADR-018 |
| DISC-04 | Maker-checker approval persistence | Sections 10.1, 13, 15.4, and ADR-017 require maker-checker dual-control approval where requester ≠ approver for sensitive rule publishing, policy activation, model promotion, and high-impact case resolutions, yet no `approval_requests` table appears in Section 9.2. | Add tenant-scoped `approval_requests` table in Migration `0009` (linking `organization_id`, `resource_type`, `resource_id`, `action`, `requested_by`, `approved_by`, `status`, `decision_notes`, `payload_json`, `CHECK (approved_by IS NULL OR approved_by <> requested_by)`). | ADR-017 |
| DISC-05 | Tenant-scoped Paystack webhook routing | Section 12.6 defines `POST /webhooks/paystack/{integration_id}` while Section 9.2 only lists `payment_providers`. | Add `organization_integrations` table in Migration `0014` linking `id` (`integration_id`), `organization_id`, `provider_id`, `environment` (`CHECK (environment = 'SANDBOX_TEST')`), `webhook_secret_ref`, `api_key_ref`, `status`, ensuring webhook requests resolve the exact tenant without trusting payload tenant IDs. | ADR-010, ADR-019 |
| DISC-06 | Local Auth vs AWS Cognito Parity | Section 10 requires OAuth 2.0 / OIDC Authorization Code Flow with PKCE via Keycloak locally and Amazon Cognito on AWS, with server-managed `HttpOnly` sessions and no browser `localStorage` tokens. | Abstract OIDC provider behind an `OIDCIdentityProvider` port (`issuer`, JWKS URI, authorization/token/userinfo endpoints, PKCE S256, nonce/state in Redis/MySQL) with pre-provisioned Keycloak realm import locally (`finguard-realm.json`) and Cognito Terraform configuration for AWS sandbox. | ADR-009 |
| DISC-07 | Multi-currency aggregation in analytics | Section 20.4 forbids summing monetary values across currencies without a documented conversion policy. | Group all monetary KPIs (`total_transaction_value`, `flagged_financial_exposure`, `confirmed_fraud_loss`) by `currency` (e.g., `NGN`, `USD`, `GBP`) in both API responses and ECharts views, with optional explicit currency filter — zero silent cross-currency summation. | ADR-019 |
| DISC-08 | `t3.large` vs `t3.medium` AWS sizing | Section 29.1 specifies `t3.large` (8 GB RAM) baseline while requesting evaluation of `t3.medium` (4 GB RAM). | Full stack (MySQL 8.4 + Redis + RabbitMQ + FastAPI + Celery worker + Outbox + Frontend/Nginx) requires ~3.5–5.5 GB active RAM under load; `t3.medium` risks OOM kills during ML inference or bulk CSV ingestion unless RabbitMQ/MLflow/monitoring are disabled and training runs externally. Recommend `t3.large` as baseline, with Terraform `instance_type` parameterized so `t3.medium` can be used only with the lightweight profile. | ADR-013 |

---

## 4. Comprehensive Gap Analysis Against All 33 Architectural Deliverables

Every deliverable starts at **0% implemented (Greenfield)** as of Phase 0 inspection:

| # | Architectural Deliverable | Current State | Implementation Gap | Target Milestone | Priority |
|---|---|---|---|---|---|
| 01 | Executive summary and product vision | Not Started | READMEs, architecture overview, portfolio vision docs | M0, M16 | P1 |
| 02 | Business requirements and use cases | Not Started | Domain use cases across 15 backend modules | M2–M8 | P0 |
| 03 | Functional and non-functional requirements | Not Started | RTM tracking, latency/throughput/coverage benchmarks | M0, M11 | P0 |
| 04 | High-level system architecture | Not Started | Modular monolith + async workers + Nginx + MySQL/Redis/RabbitMQ | M1, M16 | P0 |
| 05 | C4 architectural diagrams | Not Started | Mermaid C4 L1/L2/L3 + sequence/ERD/AWS/DR diagrams in `docs/architecture/` | M16 | P1 |
| 06 | Standalone backend Clean Architecture | Not Started | `finguard-ai-backend/` with 15 domain modules (`domain`/`application`/`infrastructure`/`presentation`) | M1–M8 | P0 |
| 07 | Standalone React & TypeScript frontend | Not Started | `finguard-ai-frontend/` with 20 functional pages, ECharts, TanStack Query, Zustand, Zod | M1, M9 | P0 |
| 08 | MySQL 8.4 LTS schema and ERD | Not Started | All 48+ tables (46 core + `approval_requests`, `organization_integrations`), BINARY(16) UUIDv7, BIGINT minor units, constraints, ERD | M2 | P0 |
| 09 | Ordered database migration sequence | Not Started | Alembic revisions `0001` through `0020` verified on empty MySQL 8.4 | M2 | P0 |
| 10 | Entity relationships and domain models | Not Started | Pure Python domain entities/VOs decoupled from SQLAlchemy/FastAPI | M2–M8 | P0 |
| 11 | REST API endpoints and contracts | Not Started | `/api/v1/*` endpoints, RFC 9457 Problem Details, canonical OpenAPI spec, generated TS types | M2–M9 | P0 |
| 12 | Authentication and authorization | Not Started | Backend-mediated OIDC + PKCE (Keycloak/Cognito), `HttpOnly` server sessions, MFA, CSRF, API clients | M2 | P0 |
| 13 | Roles and permissions matrix | Not Started | 9 roles, fine-grained permissions, limited resource scopes, maker-checker enforcement | M2 | P0 |
| 14 | Dashboard UI/UX specification | Not Started | Deep navy `#0F172A` / blue `#2563EB` design system, light/dark themes, WCAG 2.2 AA, 20 pages, risk & eval simulators | M9 | P0 |
| 15 | Caching, performance & hybrid fraud scoring | Not Started | Redis tenant-namespaced cache (60s/30s/5m TTLs), hybrid 0.60/0.25/0.15 engine, overrides, fallbacks | M4–M6 | P0 |
| 16 | Background processing & event-driven architecture | Not Started | 13 domain events, transactional outbox publisher, RabbitMQ + Celery 8 queues, idempotent consumers, DLQ | M6 | P0 |
| 17 | Third-party sandbox integrations | Not Started | `PaymentEventProvider` protocol, Paystack Test Mode adapter (HMAC-SHA512), Mailpit, S3/local storage, simulator | M8 | P1 |
| 18 | Security architecture and threat modelling | Not Started | STRIDE threat model, tenant isolation suite, CSP/headers/rate limits, Ruff/Bandit/pip-audit/Trivy/Checkov/Gitleaks | M2, M10 | P0 |
| 19 | Error handling and resilience | Not Started | Timeouts, exponential backoff + jitter, circuit breakers, fallback policies, fault-injection recovery tests | M6, M10, M11 | P0 |
| 20 | Logging, monitoring and observability | Not Started | Structured JSON logs with correlation/trace IDs, OpenTelemetry, Prometheus app + ML metrics, Grafana dashboards | M10 | P1 |
| 21 | Unit, integration, E2E & ML testing | Not Started | Pytest, Testcontainers MySQL 8.4/Redis/RabbitMQ, HTTPX, Pandera, Vitest, RTL, Playwright, k6/Locust | M2–M11 | P0 |
| 22 | Docker and Docker Compose configuration | Not Started | Multi-stage non-root Dockerfiles (`finguard-ai-backend`, `finguard-ai-frontend`), 15 Compose services, dev/demo/obs profiles | M1, M12 | P0 |
| 23 | GitHub repository strategy | Not Started | Two separate repos, branch protection docs, OpenAPI contract sync, clean commits | M1, M13 | P1 |
| 24 | GitHub Actions CI/CD pipelines | Not Started | Independent backend & frontend workflows, SHA-pinned actions, Docker Hub publish, GitHub OIDC -> AWS SSM + server deploy lock | M13 | P1 |
| 25 | AWS cloud deployment architecture | Not Started | Single-EC2 `t3.large` sandbox plan + future multi-AZ production blueprint doc | M14 | P1 |
| 26 | Infrastructure as Code (Terraform) | Not Started | 7 modular Terraform modules (`networking`, `iam`, `github_oidc`, `ec2`, `storage`, `monitoring`, `budgets`), Launch Template + EC2 + idempotent `user-data.sh` | M14 | P1 |
| 27 | Backup and disaster recovery | Not Started | MySQL daily consistent logical backup script, checksum verify, S3 archival, tested restore drill, 4 runbooks | M12, M14, M16 | P1 |
| 28 | Sandbox data and demonstration accounts | Not Started | Seeded deterministic synthetic generator (3 orgs, 15 users, 10k customers, 100k txns / light profile, 1% fraud, 15 rules, 100 cases, 3 ML versions) + 6 demo identities | M5, M12 | P0 |
| 29 | Phased implementation roadmap | In Progress | Ordered M0–M16 plan with gates in `docs/implementation-plan.md` | M0 | P0 |
| 30 | Acceptance criteria and quality gates | In Progress | Evidence-backed verification checklist across all 6 categories | M0–M16 | P0 |
| 31 | Architecture Decision Records | Not Started | ADR-001 through ADR-020 (plus schema reconciliation notes) in `docs/adr/` | M16 | P1 |
| 32 | Portfolio documentation & demo strategy | Not Started | Complete backend/frontend READMEs (PowerShell setup), dataset/model cards, evaluation report, live walkthrough script | M16 | P1 |
| 33 | Ordered implementation master prompt | In Progress | Strict adherence tracked via `requirements-traceability-matrix.md` and `implementation-progress.md` | M0–M16 | P0 |

---

## 5. Early Security & Operational Risks Identified

1. **Cross-Tenant Leakage (MySQL lacks native RLS):** Mitigated by mandatory `TenantContext` injection from verified session/API client membership, repository-level `WHERE organization_id = :org_id` predicates, composite unique keys containing `organization_id`, tenant-prefixed Redis keys (`fg:{org_id}:...`), tenant-prefixed S3 keys (`tenants/{org_id}/...`), and blocking CI cross-tenant tests.
2. **Duplicate Transaction Commits Under Concurrency:** Mitigated by MySQL `UNIQUE (organization_id, api_client_id, idempotency_key)` and `UNIQUE (organization_id, provider_code, external_reference)` with canonical SHA-256 request payload hashing (`409 Conflict` on mismatch) and `READ COMMITTED` atomic transactions.
3. **ML Label Leakage & Rule Circularity:** Synthetic fraud labels must be generated from an underlying latent fraud propensity process (not simply re-running the deterministic fraud rules), with strict chronological `train / validation / test` splits and training-only fit for scalers/encoders.
4. **Unsafe Model Deserialization & Tampering:** Avoid unverified pickle loading from untrusted sources; compute and verify SHA-256 artifact checksums against `ml_model_versions` before loading, serialize XGBoost models via native JSON/UBJ format and scikit-learn models via `skops` / checksum-verified `joblib` restricted to approved registry paths only.
5. **Workstation Memory Exhaustion During Local Execution:** With 0.48 GB free RAM currently available on the host, starting all 15 containers simultaneously could fail or thrash swap. Mitigation: container `mem_limit` caps in `compose.yaml`, default lightweight profile (`mysql`, `redis`, `rabbitmq`, `finguard-backend`, `finguard-worker`, `finguard-outbox`, `finguard-frontend`, `nginx`, `keycloak`, `mailpit`), and optional Docker profiles (`mlflow`, `observability`, `training`) enabled on demand.
6. **Accidental AWS Provisioning or Secret Leakage:** Strict enforcement of no `terraform apply` before explicit user approval, `.gitignore`/`.dockerignore` secret hygiene, GitHub OIDC without static AWS keys, and Paystack test-mode-only guardrails (`sk_test_*` validation).
