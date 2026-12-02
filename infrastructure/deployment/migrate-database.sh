#!/usr/bin/env bash
# Controlled Alembic Database Migration Runner against Private Amazon RDS MySQL 8.4 LTS (TLS Verified)
# Uses dedicated migration credentials (/finguard-ai/sandbox/migration_db_user & migration_db_password)
# when present in SSM .env, falling back safely to DB_USER/DB_PASSWORD during initial sandbox setup.

set -euo pipefail

IMAGE_REF="${1:?Usage: migrate-database.sh <backend-image-ref>}"
APP_DIR="${APP_DIR:-/opt/finguard-ai}"

set -a
# shellcheck disable=SC1091
source "${APP_DIR}/.env"
set +a

MIG_USER="${MIGRATION_DB_USER:-${DB_USER}}"
MIG_PASS="${MIGRATION_DB_PASSWORD:-${DB_PASSWORD}}"

echo "[migrate-db] Executing alembic upgrade head against ${DB_HOST}:${DB_PORT}/${DB_NAME} (TLS CA verified)..."
docker run --rm \
  --memory=384m \
  -v /opt/finguard-ai/certs/rds-global-bundle.pem:/etc/ssl/certs/rds-global-bundle.pem:ro \
  -e "DB_HOST=${DB_HOST}" \
  -e "DB_PORT=${DB_PORT}" \
  -e "DB_NAME=${DB_NAME}" \
  -e "DB_USER=${MIG_USER}" \
  -e "DB_PASSWORD=${MIG_PASS}" \
  -e "DB_SSL_CA=/etc/ssl/certs/rds-global-bundle.pem" \
  "${IMAGE_REF}" \
  alembic upgrade head

echo "[migrate-db] Migrations applied and verified at head."
