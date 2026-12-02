# FinGuard AI — Technology Compatibility Assessment (Phase 0)

**Document Version:** 1.0  
**Verified Date:** 2026-11-24  
**Target Runtimes:** Python 3.13 (`3.13.18` local / `python:3.13-slim` container), Node.js 24 (`24.18.0` local / `node:24-slim` build container), MySQL 8.4 LTS

---

## 1. Compatibility Verification Policy

Per Section 4.3:
- All dependencies, container base images, and GitHub Actions will be pinned to verified compatible versions.
- Reproducible lockfiles (`uv.lock` for backend, `pnpm-lock.yaml` for frontend) will be generated and committed in Milestone M1.
- Any version conflict discovered during lockfile resolution will be documented in this file with root cause and compatible replacement before proceeding.

---

## 2. Backend Stack Compatibility Matrix (Python 3.13)

| Technology | Target Version Strategy | Python 3.13 Compatibility | Key Compatibility Notes & Guardrails |
|---|---|---|---|
| **Python** | `3.13.x` (`3.13.18` local, `python:3.13.18-slim` or latest pinned `3.13-slim` digest in Docker) | Native baseline | Host default `python` is `3.14.6`; enforce `.python-version = 3.13` and `requires-python = ">=3.13,<3.14"` in `pyproject.toml` so `uv` selects CPython 3.13.18 (never 3.14, where ML C-extensions may lack wheels). |
| **uv** | `0.13.6` (detected locally; pinned `ghcr.io/astral-sh/uv:0.13.6` in Dockerfile) | Full | Located at `C:\Users\LENOVO\AppData\Roaming\Python\Python314\Scripts\uv.exe`; add to `PATH` or call explicitly. |
| **FastAPI** | `>=0.115,<1.0` (pin exact resolved version in `uv.lock`) | Full | Fully Pydantic v2 native. |
| **Uvicorn** | `uvicorn[standard]` pinned in `uv.lock` | Full | Use `--workers` appropriately in Linux containers; `uvloop`/`httptools` on Linux, standard asyncio fallback on Windows. |
| **Pydantic v2** | `pydantic>=2.10,<3.0`, `pydantic-settings>=2.7,<3.0` | Full | Pre-built `pydantic-core` cp313 wheels on Windows and Linux. |
| **SQLAlchemy 2.x** | `sqlalchemy[asyncio]>=2.0.36,<2.2` + explicit `greenlet>=3.1` | Full | **Important finding:** SQLAlchemy 2.1+ unbundles `greenlet` by default; declare `greenlet` explicitly so async ORM sessions work reliably. |
| **asyncmy** | `asyncmy>=0.2.10` | Supported (Cython wheel) | Pre-built cp313 wheels available on PyPI. Keep `cryptography` installed for MySQL 8.4 `caching_sha2_password` authentication over TLS/local sockets. Also include `pymysql` if Alembic sync fallback or Celery sync DB helper is needed, or run Alembic natively via `async_engine` (`run_sync`). |
| **Alembic** | `alembic>=1.14,<2.0` | Full | Configure async `env.py` using `asyncmy` + `connection.run_sync()`. |
| **MySQL 8.4 LTS** | Docker image `mysql:8.4` (pinned minor tag e.g. `mysql:8.4.x`) | N/A (Server) | Default InnoDB, `utf8mb4_0900_ai_ci`, `UTC` timezone, `READ-COMMITTED` isolation, `BINARY(16)` UUIDv7 PKs. |
| **Redis** | Server `redis:7.4-alpine`; Python `redis>=5.2` (hiredis optional) | Full | Async client for FastAPI, sync client for Celery workers. Tenant-prefixed keys `fg:{org_id}:...`. |
| **RabbitMQ** | Server `rabbitmq:3.13-management-alpine` or `rabbitmq:4.0-management-alpine` | N/A (Broker) | Management UI restricted to internal network / loopback only. |
| **Celery** | `celery>=5.5,<6.0` (`kombu`, `billiard`, `amqp`) | Full (pure Python wheel) | Confirmed Python 3.13 support in Celery 5.5+. Separate queues (`fraud.scoring`, `fraud.alerts`, `fraud.notifications`, `ml.training`, `ml.monitoring`, `reports.generation`, `integrations.webhooks`, `dead-letter`). |
| **NumPy / Pandas** | `numpy>=2.1,<3.0`, `pandas>=2.2,<3.0` | Full (cp313 wheels) | Verify `shap` and `pandera` compatibility with NumPy 2.x during `uv lock`; if `shap`/`numba` requires `numpy<2.3`, let `uv` resolve exact compatible constraint and record here. |
| **Pandera** | `pandera[pandas]>=0.22` | Full (pure Python wheel) | Used for strict training/inference dataframe schema validation. |
| **Scikit-learn** | `scikit-learn>=1.6,<2.0` | Full (cp313 wheels) | Used for Logistic Regression, Random Forest, Isolation Forest, preprocessing pipelines, calibration, metrics. |
| **XGBoost** | `xgboost>=2.1,<4.0` (3.x supports cp313 natively) | Full (cp313 wheels) | Serialize artifacts using native `.ubj`/`.json` + SHA-256 verification. |
| **SHAP** | `shap>=0.46` | Supported (`abi3`/cp313) | Watch transitive `numba`/`llvmlite` Python 3.13 wheel constraint; verify exact resolved version during `uv lock` in M1. Use `TreeExplainer` for XGBoost/RF and `LinearExplainer` for Logistic Regression. |
| **MLflow** | `mlflow-skinny` or `mlflow>=2.19` | Supported (check `pyarrow` cp313 wheel) | Pin compatible `mlflow` + `pyarrow` in `uv.lock`; separate MLflow tracking server container in Compose optional profile (`mlflow`) so local dev RAM stays lean. |
| **Auth / Crypto / HTTP** | `httpx>=0.28`, `authlib>=1.4` or `PyJWT[crypto]>=2.10`, `cryptography>=44.0`, `uuid6` (or native RFC 9562 UUIDv7 generator) | Full | Standard OIDC JWKS signature verification via `PyJWT[crypto]`/`authlib` (zero custom JWT crypto). |
| **PDF / Reporting** | `reportlab>=4.2` (pure Python, zero GTK/Cairo OS deps) | Full | Chosen over WeasyPrint to keep Docker images minimal, portable on Windows + Linux, and fast. |
| **Observability** | `structlog`, `prometheus-client`, `opentelemetry-api`, `opentelemetry-sdk`, `opentelemetry-instrumentation-fastapi`, `opentelemetry-exporter-otlp` | Full | Low-cardinality Prometheus labels strictly enforced. |
| **Testing & Security** | `pytest`, `pytest-asyncio`, `pytest-cov`, `httpx`, `testcontainers[mysql,redis,rabbitmq]`, `ruff`, `mypy`, `bandit`, `pip-audit` | Full | Real MySQL 8.4, Redis, and RabbitMQ in integration tests — no SQLite substitution. |

---

## 3. Frontend Stack Compatibility Matrix (Node.js 24 & React 19)

| Technology | Target Version Strategy | React 19 / Node 24 Compatibility | Key Compatibility Notes & Guardrails |
|---|---|---|---|
| **Node.js** | `24.x` (`v24.18.0` local, `node:24-slim` Docker build stage) | Native baseline | Verified locally. |
| **pnpm** | `pnpm@10.x` via Corepack `0.35.0` (`packageManager` field in `package.json`) | Full | Generates reproducible `pnpm-lock.yaml`; use `--frozen-lockfile` in Docker & CI. |
| **React & React DOM** | `react@^19.0.0`, `react-dom@^19.0.0` | Native baseline | Strict Mode enabled. |
| **TypeScript** | `typescript@^5.8.0` | Full | Strict mode (`strict: true`, `noUncheckedIndexedAccess: true`). |
| **Vite** | `vite@^6.3.0` (or `7.x`/`8.x` once plugin peer deps verified with `@vitejs/plugin-react` & `vitest`) | Full | Verify `@tailwindcss/vite`, `@vitejs/plugin-react`, and `vitest` peer compatibility when creating `pnpm-lock.yaml` in M1; prefer the highest Vite major where all plugins have zero peer conflicts. |
| **Tailwind CSS** | `tailwindcss@^4.1.0` + `@tailwindcss/vite` (or `tailwindcss@^3.4` if shadcn/ui template requires; Tailwind v4 is fully supported by shadcn/ui now) | Full | Use CSS tokens matching Deep Navy `#0F172A`, Accent Blue `#2563EB`, and semantic risk colors with light/dark theme toggle. |
| **shadcn/ui (Radix UI)** | `@radix-ui/*` React 19 compatible releases + `lucide-react` + `class-variance-authority` + `clsx` + `tailwind-merge` | Full | Verify zero React 19 peer warnings during `pnpm install`. |
| **React Router** | `react-router@^7.5.0` (library mode) | Full | Protected routes + role-aware UI guards (never replacing backend RBAC). |
| **TanStack Query** | `@tanstack/react-query@^5.70.0` | Full | Server-state caching, optimistic invalidation, server-side pagination/filtering. |
| **Zustand** | `zustand@^5.0.0` | Full | Local UI state only (sidebar state, theme, active filters, selected org context mirrored from `/auth/me` — **never** access/refresh tokens in `localStorage`). |
| **React Hook Form + Zod** | `react-hook-form@^7.55.0`, `zod@^3.24.0`, `@hookform/resolvers@^5.0.0` | Full | Form validation matching backend Pydantic schemas. |
| **Apache ECharts** | `echarts@^5.6.0` (or `6.x` — verify TypeScript typings + responsive React wrapper component) | Full | Wrap directly in a typed React 19 `EChartCanvas` hook/component (`ResizeObserver` + theme switching) to avoid outdated third-party wrapper React 19 peer conflicts. |
| **OpenAPI Type Generation** | `openapi-typescript@^7.6.0` | Full | Generates `src/api/generated/schema.d.ts` from canonical backend OpenAPI JSON contract. |
| **Testing & Lint** | `vitest`, `@testing-library/react@^16.2`, `@testing-library/jest-dom`, `@testing-library/user-event`, `jsdom`, `@playwright/test`, `eslint@^9`, `typescript-eslint` | Full | `@testing-library/react` v16+ is required for React 19 support. |

---

## 4. Infrastructure, Container & CI/CD Pinned Baselines

| Component | Pinned Base Image / Version Strategy | Security & Operations Notes |
|---|---|---|
| Backend Image | `python:3.13-slim-bookworm` (multi-stage with `ghcr.io/astral-sh/uv:0.13.6`) | Non-root `finguard` UID 10001, read-only friendly app dir, healthcheck included. |
| Frontend Image | Build: `node:24-slim`; Runtime: `nginxinc/nginx-unprivileged:1.27-alpine` | Non-root UID 101, SPA fallback routing, security headers (CSP, X-Frame-Options, Referrer-Policy). |
| Reverse Proxy | `nginx:1.27-alpine` (or `nginxinc/nginx-unprivileged:1.27-alpine`) | Routes `/api/*` to backend, `/` to frontend; blocks direct external access to internal services. |
| MySQL | `mysql:8.4` | Internal network only (`expose: 3306`, no public port), persistent named volume. |
| Redis | `redis:7.4-alpine` | Internal network only, password-authenticated (`--requirepass`), `maxmemory` cap configured. |
| RabbitMQ | `rabbitmq:3.13-management-alpine` (or `4.0-management-alpine`) | Internal network only, durable queues + DLX, persistent volume. |
| Keycloak | `quay.io/keycloak/keycloak:26.0` | Local OIDC provider with realm JSON import (`finguard`), PKCE S256 enforced, bound only to `127.0.0.1:8180`. |
| Mailpit | `axllent/mailpit:v1.21` | Local sandbox SMTP (`1025` internal) + UI bound only to `127.0.0.1:8026` (avoids host `8025` collision). |
| MLflow | `ghcr.io/mlflow/mlflow:v2.20.x` (or built via backend image under Compose `mlflow` profile) | Optional profile to preserve workstation RAM; backed by MySQL or local volume + artifact store. |
| Prometheus / Grafana | `prom/prometheus:v3.2.0`, `grafana/grafana:11.5.0` | Optional `observability` profile in Compose. |
| Terraform | `>= 1.10, < 2.0` (verified locally on `v1.15.8`), `hashicorp/aws ~> 5.80` | Encrypted S3 remote state + state locking (`use_lockfile = true` / DynamoDB), explicit `allowed_account_ids` guard. |
| GitHub Actions | Full 40-char commit SHA pinning (e.g., `actions/checkout@<sha>`, `aws-actions/configure-aws-credentials@<sha>`) | Zero static AWS keys; GitHub OIDC (`id-token: write`) + scoped Docker Hub secret. |

---

## 5. Compatibility Verification Log (Resolved Lockfiles & Security Audits)

- **2026-11-24 (M1 Backend `uv.lock` on CPython 3.13.18):** Resolved and locked 172 packages cleanly: `fastapi 0.165.0`, `pydantic 2.x`, `sqlalchemy 2.1.9`, `asyncmy 0.2.18`, `alembic 1.20.1`, `celery 5.7.0`, `redis 6.4.0`, `xgboost 3.4.1`, `scikit-learn 1.9.1`, `shap 0.54.1`, `pandera 0.36.0`, `mlflow-skinny 3.18.0`, `reportlab 4.5.1`, `pytest 9.2.0`, `ruff 0.17.6`, `mypy 1.20.2`, `bandit 1.9.4`, `pip-audit 2.10.1`.
- **2026-11-24 (MLflow 3.18.0 Override — ADR-012):** MLflow 3.18.0 rejected legacy `file:///mlruns` tracking URI (`MlflowException: The filesystem tracking backend is in maintenance mode`). Switched default tracking URI to SQLite (`sqlite:///mlruns/mlflow.db`) across `ml/training/train_pipeline.py`, `.env.example`, and `compose.yaml`.
- **2026-11-24 (Starlette / Pytest-Asyncio Warnings Fixed):** Updated `HTTP_422_UNPROCESSABLE_ENTITY` to `HTTP_422_UNPROCESSABLE_CONTENT` in `app/core/exceptions.py`; pinned `asyncio_default_fixture_loop_scope = "function"` in `pyproject.toml`.
- **2026-11-24 (Backend `pip-audit` Remediation):** Initial `pip-audit` flagged `cryptography 46.0.7` (7 CVEs fixed in `>=50.0.0`). Upgraded constraint to `cryptography>=50.0.0,<52.0.0` (`cryptography 50.0.2` locked in `uv.lock`) → re-ran `pip-audit`: **`No known vulnerabilities found`** (0 vulnerabilities).
- **2026-11-24 (Frontend `pnpm-lock.yaml` on Node 24.18.0 / `pnpm 10.6.5`):** Resolved 438 packages cleanly (`react 19`, `vite 6.4.6`, `typescript`, `echarts`, `openapi-typescript 7.13.0`, `vitest 3.2.7`, `@testing-library/jest-dom 6.9.1` replacing deprecated `6.10.0`). Added `pnpm.onlyBuiltDependencies: ["esbuild"]` for `pnpm v10` build-script approval.
- **2026-11-24 (Frontend `pnpm audit` Honest Findings):**
  - `tinypool@1.1.1` (transitive **devDependency ONLY** via `vitest@3.2.7`; NOT shipped in production Nginx static bundle).
  - `zod@3.25.76` (GHSA-mrhx-c7xc-m3w5, patched in `zod >= 4.6.6`, which carries breaking v4 schema resolver changes with `@hookform/resolvers`; tracked in risk register for next major frontend upgrade).
- **2026-12-02 (Docker Build Resilience):** Added `UV_HTTP_TIMEOUT=300`, `UV_CONCURRENT_DOWNLOADS=4`, BuildKit cache mount `--mount=type=cache,target=/root/.cache/uv` in backend `Dockerfile`, and `pnpm` fetch-retry settings + `--mount=type=cache,target=/pnpm/store` in frontend `Dockerfile` to prevent slow-network extraction timeouts on large ML wheels (`scipy`, `xgboost`).
