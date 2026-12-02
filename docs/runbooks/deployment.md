# Deployment Runbook

## 1. Local Docker Compose Full-Stack Deployment

```powershell
Set-Location c:\Users\LENOVO\FinguardAI\finguard-ai-backend

# Build production images for both backend and frontend
docker compose build

# Start core data services, apply Alembic migrations, and bring up API, workers, frontend, and Nginx
docker compose up -d

# Verify container health
docker compose ps

# Verify liveness & readiness probes through Nginx reverse proxy
Invoke-RestMethod http://127.0.0.1:8088/api/v1/health/live
Invoke-RestMethod http://127.0.0.1:8088/api/v1/health/ready
```

## 2. Sandbox Seeding & Demo Credentials

```powershell
# Lightweight workstation profile (5,000 scored transactions, 3 orgs, 15 users, 500 customers, 16 rules, 36 cases)
.\.venv\Scripts\python.exe scripts\seed_sandbox.py --profile light

# Full demonstration profile (100,000 transactions)
.\.venv\Scripts\python.exe scripts\seed_sandbox.py --profile full
```

Generated demo credentials are written ONLY to gitignored `local_storage/sandbox_demo_credentials.json`.

## 3. AWS Sandbox Automated Deployment (GitHub Actions OIDC + SSM Lock)

1. Push to `main` in `finguard-ai-backend` or `finguard-ai-frontend`.
2. GitHub Actions validates lint, typechecks, tests, security scans, builds the immutable `sha-<12>` image, scans with Trivy, and pushes to Docker Hub.
3. If `vars.ENABLE_AWS_SANDBOX_DEPLOY == 'true'`, the workflow assumes `vars.AWS_DEPLOY_ROLE_ARN` via **GitHub OIDC** (zero static AWS keys) and executes `/opt/finguard-ai/infrastructure/deployment/deploy-lock.sh <backend|frontend> <image-ref>` via AWS SSM Run Command.
4. `deploy-lock.sh` acquires an exclusive `flock` (`/var/lock/finguard-deploy.lock`), pulls the image, runs `alembic upgrade head` (for backend), restarts services, and verifies `http://127.0.0.1/api/v1/health/ready` before saving `.deployed-images.env`.
