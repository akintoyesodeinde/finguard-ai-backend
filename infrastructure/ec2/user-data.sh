#!/usr/bin/env bash
# FinGuard AI AWS EC2 Launch Template Bootstrap Script (Amazon Linux 2023 x86_64 — 1 GiB Micro Profile)
# Strictly IDEMPOTENT; contains ZERO embedded secrets, passwords, or Docker Hub tokens.
# Runtime secrets are retrieved dynamically via FinGuardAI-EC2-InstanceRole from AWS SSM Parameter Store.

set -euo pipefail

LOG_FILE="/var/log/finguard-bootstrap.log"
exec > >(tee -a "$LOG_FILE") 2>&1

PROJECT_NAME="${project_name}"
ENVIRONMENT="${environment}"
AWS_REGION="${aws_region}"
S3_BUCKET="${s3_bucket_name}"
DOCKERHUB_OWNER="${dockerhub_owner}"
RDS_ENDPOINT="${rds_endpoint}"
RDS_PORT="${rds_port}"
RDS_DB_NAME="${rds_db_name}"
BACKEND_TAG="${backend_tag}"
FRONTEND_TAG="${frontend_tag}"
ENABLE_SWAP="${enable_swap}"
APP_DIR="/opt/finguard-ai"

echo "[finguard-bootstrap] $(date -u +%Y-%m-%dT%H:%M:%SZ) Starting idempotent bootstrap for $${PROJECT_NAME}-$${ENVIRONMENT}"

# 1. Update OS packages & install required tools (Docker, jq, util-linux/flock; AL2023 preinstalls curl-minimal)
dnf update -y --security || true
dnf install -y docker jq util-linux ca-certificates

# 2. Install Docker Compose v2 CLI plugin (idempotent)
COMPOSE_BIN="/usr/libexec/docker/cli-plugins/docker-compose"
if [ ! -x "$COMPOSE_BIN" ]; then
  mkdir -p /usr/libexec/docker/cli-plugins
  curl -fsSL "https://github.com/docker/compose/releases/download/v2.32.4/docker-compose-linux-x86_64" -o "$COMPOSE_BIN"
  chmod +x "$COMPOSE_BIN"
fi

# 3. Configure bounded Docker JSON log rotation (protects minimal 20 GiB EBS root volume)
mkdir -p /etc/docker
cat <<'DOCKERCFG' > /etc/docker/daemon.json
{
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "10m",
    "max-file": "3"
  },
  "live-restore": true
}
DOCKERCFG

systemctl enable --now docker

# 4. Ensure AWS Systems Manager Agent is active (no SSH port 22 exposed)
systemctl enable --now amazon-ssm-agent

# 5. Optional 1 GiB protected swapfile on encrypted gp3 EBS root volume (OOM safety cushion for 1 GiB micro)
if [ "$${ENABLE_SWAP}" = "true" ] && [ ! -f /swapfile ]; then
  fallocate -l 1G /swapfile || dd if=/dev/zero of=/swapfile bs=1M count=1024
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  if ! grep -q '^/swapfile ' /etc/fstab; then
    echo '/swapfile swap swap defaults 0 0' >> /etc/fstab
  fi
  sysctl -w vm.swappiness=20 || true
  echo 'vm.swappiness=20' > /etc/sysctl.d/99-finguard-swap.conf
fi

# 6. Create deployment directory structure & strict permissions
mkdir -p "$${APP_DIR}/deployment" "$${APP_DIR}/certs" "$${APP_DIR}/state"
chmod 750 "$${APP_DIR}"

# 7. Download official Amazon RDS Global TLS CA Bundle for verified MySQL 8.4 TLS connections
curl -fsSL "https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem" -o "$${APP_DIR}/certs/rds-global-bundle.pem"
chmod 644 "$${APP_DIR}/certs/rds-global-bundle.pem"

# 8. Download lightweight compose, Nginx config, systemd unit, and deployment scripts privately from S3
# Bootstrap Bundle Hash: ${bootstrap_manifest_hash}
mkdir -p "$${APP_DIR}/bootstrap"
for attempt in 1 2 3 4 5; do
  if aws s3 cp "s3://$${S3_BUCKET}/bootstrap/" "$${APP_DIR}/bootstrap/" --recursive --region "$${AWS_REGION}"; then
    break
  fi
  echo "[finguard-bootstrap] Waiting for IAM instance profile / S3 bootstrap assets (attempt $${attempt}/5)..."
  sleep 5
done

cp "$${APP_DIR}/bootstrap/compose.aws.yaml" "$${APP_DIR}/compose.aws.yaml"
cp "$${APP_DIR}/bootstrap/nginx.conf" "$${APP_DIR}/deployment/nginx.conf"
cp "$${APP_DIR}/bootstrap/finguard-ai.service" /etc/systemd/system/finguard-ai.service
cp "$${APP_DIR}/bootstrap/deploy-backend.sh" "$${APP_DIR}/deployment/deploy-backend.sh"
cp "$${APP_DIR}/bootstrap/deploy-frontend.sh" "$${APP_DIR}/deployment/deploy-frontend.sh"
cp "$${APP_DIR}/bootstrap/migrate-database.sh" "$${APP_DIR}/deployment/migrate-database.sh"
cp "$${APP_DIR}/bootstrap/health-check.sh" "$${APP_DIR}/deployment/health-check.sh"
cp "$${APP_DIR}/bootstrap/rollback.sh" "$${APP_DIR}/deployment/rollback.sh"

chmod 750 "$${APP_DIR}/deployment/"*.sh

# 9. Initialize immutable release manifest if absent
MANIFEST_FILE="$${APP_DIR}/state/release-manifest.env"
if [ ! -f "$MANIFEST_FILE" ]; then
  cat <<EOF > "$MANIFEST_FILE"
BACKEND_IMAGE=$${DOCKERHUB_OWNER}/finguard-ai-backend:$${BACKEND_TAG}
FRONTEND_IMAGE=$${DOCKERHUB_OWNER}/finguard-ai-frontend:$${FRONTEND_TAG}
PREV_BACKEND_IMAGE=
PREV_FRONTEND_IMAGE=
EOF
  chmod 600 "$MANIFEST_FILE"
fi

# 10. Install idempotent SSM Parameter Store sync helper (retrieves runtime secrets via EC2 IAM Role)
cat <<EOF > "$${APP_DIR}/deployment/sync-ssm-env.sh"
#!/usr/bin/env bash
set -euo pipefail
umask 077
APP_DIR="$${APP_DIR}"
PROJECT_NAME="$${PROJECT_NAME}"
ENVIRONMENT="$${ENVIRONMENT}"
AWS_REGION="$${AWS_REGION}"
S3_BUCKET="$${S3_BUCKET}"
RDS_ENDPOINT="$${RDS_ENDPOINT}"
RDS_PORT="$${RDS_PORT}"
RDS_DB_NAME="$${RDS_DB_NAME}"
EOF

cat <<'SYNCEOF' >> "$${APP_DIR}/deployment/sync-ssm-env.sh"
ENV_FILE="$${APP_DIR}/.env"
TMP_FILE="$${APP_DIR}/.env.tmp"
PREFIX="/$${PROJECT_NAME}/$${ENVIRONMENT}/"

cat <<HEADER > "$TMP_FILE"
# Auto-generated from AWS SSM Parameter Store (Standard Tier)
APP_ENV=sandbox
SANDBOX_MODE=true
ALLOW_SANDBOX_RESET=false
AWS_REGION=$${AWS_REGION}
S3_BUCKET_NAME=$${S3_BUCKET}
STORAGE_BACKEND=s3
DB_HOST=$${RDS_ENDPOINT}
DB_PORT=$${RDS_PORT}
DB_NAME=$${RDS_DB_NAME}
DB_SSL_CA=/etc/ssl/certs/rds-global-bundle.pem
DB_POOL_SIZE=3
DB_MAX_OVERFLOW=2
DB_POOL_RECYCLE=1800
LIGHTWEIGHT_OUTBOX_DIRECT_MODE=true
DISABLE_RUNTIME_ML_TRAINING=true
ML_ARTIFACTS_DIR=/app/ml/artifacts
PROMETHEUS_ENABLED=false
HEADER

aws ssm get-parameters-by-path \
  --region "$${AWS_REGION}" \
  --path "$PREFIX" \
  --with-decryption \
  --recursive \
  --query 'Parameters[*].[Name,Value]' \
  --output text 2>/dev/null | while IFS=$'\t' read -r key value; do
    [ -z "$key" ] && continue
    short_key="$${key#$PREFIX}"
    short_key="$${short_key^^}"
    short_key="$${short_key//\//_}"
    printf '%s=%s\n' "$short_key" "$value" >> "$TMP_FILE"
done

# Optional read-only Docker Hub login if private images are configured via SSM
if grep -q '^DOCKERHUB_READ_TOKEN=' "$TMP_FILE" && grep -q '^DOCKERHUB_USERNAME=' "$TMP_FILE"; then
  DH_USER=$(grep '^DOCKERHUB_USERNAME=' "$TMP_FILE" | head -n1 | cut -d= -f2-)
  DH_TOK=$(grep '^DOCKERHUB_READ_TOKEN=' "$TMP_FILE" | head -n1 | cut -d= -f2-)
  echo "$DH_TOK" | docker login -u "$DH_USER" --password-stdin >/dev/null 2>&1 || true
fi

mv "$TMP_FILE" "$ENV_FILE"
chmod 600 "$ENV_FILE"
SYNCEOF
chmod 700 "$${APP_DIR}/deployment/sync-ssm-env.sh"

# 11. Sync secrets from SSM Parameter Store (safe even if app secrets are populated right after apply)
"$${APP_DIR}/deployment/sync-ssm-env.sh" || true

# 12. Enable systemd service for automatic restart after EC2 reboot
systemctl daemon-reload
systemctl enable finguard-ai.service

# 13. Pull images and start services if RDS credentials & Docker Hub images are ready
if grep -q '^DB_PASSWORD=' "$${APP_DIR}/.env" && grep -q '^DB_USER=' "$${APP_DIR}/.env"; then
  systemctl start finguard-ai.service || true
  "$${APP_DIR}/deployment/health-check.sh" || echo "[finguard-bootstrap] Initial health check deferred until SSM app secrets & images are published."
else
  echo "[finguard-bootstrap] Waiting for /finguard-ai/sandbox/db_user and db_password SSM parameters before starting stack."
fi

echo "[finguard-bootstrap] $(date -u +%Y-%m-%dT%H:%M:%SZ) Bootstrap completed cleanly." > "$${APP_DIR}/state/bootstrap-complete.txt"
echo "[finguard-bootstrap] Bootstrap finished successfully."
