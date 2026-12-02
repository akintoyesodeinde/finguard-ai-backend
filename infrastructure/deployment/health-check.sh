#!/usr/bin/env bash
# FinGuard AI AWS Sandbox Health Check & Smoke Test Script
# Usage: health-check.sh [all|backend|frontend]

set -euo pipefail

TARGET="${1:-all}"
BASE_URL="${HEALTH_BASE_URL:-http://127.0.0.1}"

check_backend() {
  echo "[health-check] Probing backend liveness & readiness (${BASE_URL}/api/v1/health/ready)..."
  for attempt in $(seq 1 24); do
    if curl -fsS "${BASE_URL}/api/v1/health/live" >/dev/null 2>&1; then
      READY_JSON=$(curl -fsS "${BASE_URL}/api/v1/health/ready" 2>/dev/null || true)
      if echo "${READY_JSON}" | jq -e '.status == "ready" and .dependencies.mysql.status == "up" and .dependencies.ml_inference.status == "up"' >/dev/null 2>&1; then
        echo "[health-check] Backend READY (RDS MySQL up + ML inference loaded): ${READY_JSON}"
        return 0
      fi
    fi
    sleep 3
  done
  echo "[health-check] ERROR: Backend failed readiness verification after 72s." >&2
  return 1
}

check_frontend() {
  echo "[health-check] Probing React SPA via Nginx (${BASE_URL}/)..."
  for attempt in $(seq 1 15); do
    BODY=$(curl -fsS "${BASE_URL}/" 2>/dev/null || true)
    if echo "${BODY}" | grep -qi "FinGuard"; then
      echo "[health-check] Frontend SPA HTTP 200 verified."
      return 0
    fi
    sleep 2
  done
  echo "[health-check] ERROR: Frontend SPA smoke check failed after 30s." >&2
  return 1
}

case "${TARGET}" in
  backend)  check_backend ;;
  frontend) check_frontend ;;
  all)      check_backend && check_frontend ;;
  *)        echo "Usage: health-check.sh [all|backend|frontend]" >&2; exit 2 ;;
esac
