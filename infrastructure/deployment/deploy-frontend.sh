#!/usr/bin/env bash
# FinGuard AI Frontend Atomic Deployment Script (AWS SSM + Shared flock)
# Invoked by FinGuardAI-Frontend-DeploymentRole via GitHub Actions frontend-cd.yml.
# STRICTLY NEVER modifies RDS, runs database migrations, or restarts finguard-backend.

set -euo pipefail

NEW_FRONTEND_IMAGE="${1:?Usage: deploy-frontend.sh <dockerhub-user/finguard-ai-frontend:sha-...>}"
APP_DIR="${APP_DIR:-/opt/finguard-ai}"
LOCK_FILE="/var/lock/finguard-deploy.lock"
MANIFEST_FILE="${APP_DIR}/state/release-manifest.env"

exec 9>"${LOCK_FILE}"
echo "[deploy-frontend] Acquiring shared deployment lock (${LOCK_FILE})..."
flock -w 300 9

cd "${APP_DIR}"
set -a
# shellcheck disable=SC1091
source "${APP_DIR}/.env"
set +a

touch "${MANIFEST_FILE}"
# shellcheck disable=SC1090
source "${MANIFEST_FILE}" || true

CURRENT_BACKEND="${BACKEND_IMAGE:-}"
PREV_FRONTEND="${FRONTEND_IMAGE:-}"

echo "[deploy-frontend] Pulling immutable frontend image: ${NEW_FRONTEND_IMAGE}"
docker pull "${NEW_FRONTEND_IMAGE}"

export BACKEND_IMAGE="${CURRENT_BACKEND}"
export FRONTEND_IMAGE="${NEW_FRONTEND_IMAGE}"

echo "[deploy-frontend] Restarting frontend container ONLY (backend & RDS untouched)..."
docker compose -f "${APP_DIR}/compose.aws.yaml" up -d --no-build --no-deps finguard-frontend
docker compose -f "${APP_DIR}/compose.aws.yaml" exec -T nginx nginx -s reload || \
  docker compose -f "${APP_DIR}/compose.aws.yaml" up -d --no-build --no-deps nginx

echo "[deploy-frontend] Executing frontend smoke tests..."
if ! "${APP_DIR}/deployment/health-check.sh" frontend; then
  echo "[deploy-frontend] ERROR: Frontend smoke test failed — initiating automatic rollback!" >&2
  "${APP_DIR}/deployment/rollback.sh" frontend "${PREV_FRONTEND}"
  exit 1
fi

cat <<EOF > "${MANIFEST_FILE}"
BACKEND_IMAGE=${CURRENT_BACKEND}
FRONTEND_IMAGE=${NEW_FRONTEND_IMAGE}
PREV_BACKEND_IMAGE=${PREV_BACKEND_IMAGE:-}
PREV_FRONTEND_IMAGE=${PREV_FRONTEND}
LAST_FRONTEND_DEPLOY_UTC=$(date -u +%Y-%m-%dT%H:%M:%SZ)
EOF
chmod 600 "${MANIFEST_FILE}"

docker image prune -f >/dev/null 2>&1 || true

echo "[deploy-frontend] SUCCESS: Deployed ${NEW_FRONTEND_IMAGE} cleanly."
