#!/usr/bin/env bash
# FinGuard AI Backend Atomic Deployment Script (AWS SSM + Shared flock)
# Invoked by FinGuardAI-Backend-DeploymentRole via GitHub Actions backend-cd.yml.

set -euo pipefail

NEW_BACKEND_IMAGE="${1:?Usage: deploy-backend.sh <dockerhub-user/finguard-ai-backend:sha-...>}"
APP_DIR="${APP_DIR:-/opt/finguard-ai}"
LOCK_FILE="/var/lock/finguard-deploy.lock"
MANIFEST_FILE="${APP_DIR}/state/release-manifest.env"

exec 9>"${LOCK_FILE}"
echo "[deploy-backend] Acquiring shared deployment lock (${LOCK_FILE})..."
flock -w 300 9

cd "${APP_DIR}"
"${APP_DIR}/deployment/sync-ssm-env.sh"

set -a
# shellcheck disable=SC1091
source "${APP_DIR}/.env"
set +a

touch "${MANIFEST_FILE}"
# shellcheck disable=SC1090
source "${MANIFEST_FILE}" || true

PREV_BACKEND="${BACKEND_IMAGE:-}"
CURRENT_FRONTEND="${FRONTEND_IMAGE:-}"

echo "[deploy-backend] Pulling immutable backend image: ${NEW_BACKEND_IMAGE}"
docker pull "${NEW_BACKEND_IMAGE}"

export BACKEND_IMAGE="${NEW_BACKEND_IMAGE}"
export FRONTEND_IMAGE="${CURRENT_FRONTEND}"

echo "[deploy-backend] Running Alembic migrations against private Amazon RDS MySQL 8.4 LTS..."
if ! "${APP_DIR}/deployment/migrate-database.sh" "${NEW_BACKEND_IMAGE}"; then
  echo "[deploy-backend] ERROR: Database migration failed! Aborting deployment (existing backend unchanged)." >&2
  exit 1
fi

echo "[deploy-backend] Restarting backend and direct RDS outbox containers..."
docker compose -f "${APP_DIR}/compose.aws.yaml" up -d --no-build finguard-backend finguard-outbox nginx

echo "[deploy-backend] Executing post-deploy health checks & smoke tests..."
if ! "${APP_DIR}/deployment/health-check.sh" backend; then
  echo "[deploy-backend] ERROR: Health checks failed — initiating automatic rollback!" >&2
  "${APP_DIR}/deployment/rollback.sh" backend "${PREV_BACKEND}"
  exit 1
fi

cat <<EOF > "${MANIFEST_FILE}"
BACKEND_IMAGE=${NEW_BACKEND_IMAGE}
FRONTEND_IMAGE=${CURRENT_FRONTEND}
PREV_BACKEND_IMAGE=${PREV_BACKEND}
PREV_FRONTEND_IMAGE=${PREV_FRONTEND_IMAGE:-}
LAST_BACKEND_DEPLOY_UTC=$(date -u +%Y-%m-%dT%H:%M:%SZ)
EOF
chmod 600 "${MANIFEST_FILE}"

# Prune dangling old images to protect minimal 20 GiB EBS root volume
docker image prune -f >/dev/null 2>&1 || true

echo "[deploy-backend] SUCCESS: Deployed ${NEW_BACKEND_IMAGE} cleanly."
