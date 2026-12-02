#!/usr/bin/env bash
# FinGuard AI Safe Container Rollback Script
# Restores the previously verified backend or frontend immutable Docker image.
# NOTE: Never runs destructive Alembic downgrades automatically; review docs/runbooks/rollback.md
# before performing any manual database schema rollback.

set -euo pipefail

COMPONENT="${1:?Usage: rollback.sh <backend|frontend> [target-image-ref]}"
APP_DIR="${APP_DIR:-/opt/finguard-ai}"
MANIFEST_FILE="${APP_DIR}/state/release-manifest.env"

set -a
# shellcheck disable=SC1091
[ -f "${APP_DIR}/.env" ] && source "${APP_DIR}/.env"
# shellcheck disable=SC1090
source "${MANIFEST_FILE}" || true
set +a

TARGET_IMAGE="${2:-}"
if [ -z "${TARGET_IMAGE}" ]; then
  if [ "${COMPONENT}" = "backend" ]; then
    TARGET_IMAGE="${PREV_BACKEND_IMAGE:-}"
  elif [ "${COMPONENT}" = "frontend" ]; then
    TARGET_IMAGE="${PREV_FRONTEND_IMAGE:-}"
  fi
fi

if [ -z "${TARGET_IMAGE}" ]; then
  echo "[rollback] ERROR: No previous verified ${COMPONENT} image recorded in ${MANIFEST_FILE}." >&2
  exit 1
fi

echo "[rollback] Restoring ${COMPONENT} to previous verified image: ${TARGET_IMAGE}"
docker pull "${TARGET_IMAGE}"

if [ "${COMPONENT}" = "backend" ]; then
  export BACKEND_IMAGE="${TARGET_IMAGE}"
  export FRONTEND_IMAGE="${FRONTEND_IMAGE}"
  docker compose -f "${APP_DIR}/compose.aws.yaml" up -d --no-build finguard-backend finguard-outbox
  "${APP_DIR}/deployment/health-check.sh" backend
elif [ "${COMPONENT}" = "frontend" ]; then
  export BACKEND_IMAGE="${BACKEND_IMAGE}"
  export FRONTEND_IMAGE="${TARGET_IMAGE}"
  docker compose -f "${APP_DIR}/compose.aws.yaml" up -d --no-build --no-deps finguard-frontend
  "${APP_DIR}/deployment/health-check.sh" frontend
else
  echo "[rollback] ERROR: Unknown component '${COMPONENT}'. Expected backend or frontend." >&2
  exit 2
fi

echo "[rollback] Rollback of ${COMPONENT} to ${TARGET_IMAGE} completed and verified healthy."
