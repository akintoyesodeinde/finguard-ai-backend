#!/usr/bin/env bash
# FinGuard AI Server-Side Deployment Lock & Atomic Rollout Wrapper
# Executed over AWS SSM Run Command by both backend and frontend GitHub Actions workflows.
# Guarantees mutual exclusion (flock) so concurrent backend + frontend pushes never corrupt compose state.

set -euo pipefail

COMPONENT="${1:?Usage: deploy-lock.sh <backend|frontend> <image-ref>}"
IMAGE_REF="${2:?Usage: deploy-lock.sh <backend|frontend> <image-ref>}"
APP_DIR="${APP_DIR:-/opt/finguard-ai}"
LOCK_FILE="/var/lock/finguard-deploy.lock"
STATE_FILE="${APP_DIR}/.deployed-images.env"

exec 9>"${LOCK_FILE}"
echo "[deploy] Waiting for exclusive deployment lock (${LOCK_FILE})..."
flock -w 300 9

cd "${APP_DIR}"
touch "${STATE_FILE}"
# shellcheck disable=SC1090
source "${STATE_FILE}" || true

PREV_BACKEND_IMAGE="${BACKEND_IMAGE:-}"
PREV_FRONTEND_IMAGE="${FRONTEND_IMAGE:-}"

if [ -x "${APP_DIR}/sync-ssm-env.sh" ]; then
  "${APP_DIR}/sync-ssm-env.sh"
fi

echo "[deploy] Pulling verified container image: ${IMAGE_REF}"
docker pull "${IMAGE_REF}"

if [ "${COMPONENT}" = "backend" ]; then
  export BACKEND_IMAGE="${IMAGE_REF}"
  export FRONTEND_IMAGE="${PREV_FRONTEND_IMAGE:-finguard-ai-frontend:latest}"
elif [ "${COMPONENT}" = "frontend" ]; then
  export FRONTEND_IMAGE="${IMAGE_REF}"
  export BACKEND_IMAGE="${PREV_BACKEND_IMAGE:-finguard-ai-backend:latest}"
else
  echo "[deploy] ERROR: Unknown component '${COMPONENT}'. Expected backend or frontend." >&2
  exit 2
fi

rollback() {
  echo "[deploy] Health verification failed — initiating automatic rollback!" >&2
  if [ -n "${PREV_BACKEND_IMAGE}" ]; then
    export BACKEND_IMAGE="${PREV_BACKEND_IMAGE}"
  fi
  if [ -n "${PREV_FRONTEND_IMAGE}" ]; then
    export FRONTEND_IMAGE="${PREV_FRONTEND_IMAGE}"
  fi
  docker compose -f compose.yaml up -d --no-build --remove-orphans
  exit 1
}

if [ "${COMPONENT}" = "backend" ]; then
  echo "[deploy] Running Alembic database migrations..."
  docker compose -f compose.yaml run --rm --no-deps backend alembic upgrade head
  docker compose -f compose.yaml up -d --no-build backend celery-worker outbox-publisher nginx
else
  docker compose -f compose.yaml up -d --no-build frontend nginx
fi

echo "[deploy] Verifying live application health through Nginx..."
HEALTH_OK=0
for attempt in $(seq 1 20); do
  if curl -fsS http://127.0.0.1/api/v1/health/ready >/dev/null 2>&1; then
    HEALTH_OK=1
    break
  fi
  sleep 3
done

if [ "${HEALTH_OK}" -ne 1 ]; then
  rollback
fi

cat <<EOF > "${STATE_FILE}"
BACKEND_IMAGE=${BACKEND_IMAGE}
FRONTEND_IMAGE=${FRONTEND_IMAGE}
LAST_DEPLOYED_UTC=$(date -u +%Y-%m-%dT%H:%M:%SZ)
EOF

echo "[deploy] Successfully deployed ${COMPONENT} (${IMAGE_REF}) and verified /api/v1/health/ready."
