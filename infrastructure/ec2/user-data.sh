#!/usr/bin/env bash
# FinGuard AI Sandbox EC2 Bootstrap Script (Idempotent)
# Rendered by Terraform templatefile(); contains ZERO embedded secrets.
# Secrets are retrieved dynamically from AWS SSM Parameter Store using the EC2 IAM instance profile.

set -euo pipefail

PROJECT_NAME="${project_name}"
ENVIRONMENT="${environment}"
AWS_REGION="${aws_region}"
S3_BUCKET="${s3_bucket_name}"
LOG_GROUP="${log_group_name}"
DOCKERHUB_OWNER="${dockerhub_owner}"
DATA_MOUNT="${data_mount_path}"
APP_DIR="/opt/finguard-ai"

export DEBIAN_FRONTEND=noninteractive

echo "[finguard-bootstrap] Starting idempotent host setup for $${PROJECT_NAME}-$${ENVIRONMENT}"

# 1. Base OS packages and AWS CLI v2 / SSM prerequisites
apt-get update -y
apt-get install -y --no-install-recommends \
  ca-certificates \
  curl \
  gnupg \
  jq \
  lsb-release \
  unzip \
  util-linux

# 2. Install Docker Engine + Docker Compose v2 plugin (idempotent)
if ! command -v docker >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo \
    "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu \
    $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -y
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
fi

systemctl enable --now docker

# 3. Ensure AWS SSM Agent is active (no SSH port 22 exposed)
if systemctl list-unit-files | grep -q snap.amazon-ssm-agent.amazon-ssm-agent.service; then
  systemctl enable --now snap.amazon-ssm-agent.amazon-ssm-agent.service
fi

# 4. Install AWS CLI v2 if absent (for SSM Parameter Store and S3 backup scripts)
if ! command -v aws >/dev/null 2>&1; then
  curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o /tmp/awscliv2.zip
  unzip -q /tmp/awscliv2.zip -d /tmp
  /tmp/aws/install
  rm -rf /tmp/aws /tmp/awscliv2.zip
fi

# 5. Format (only if unformatted) and mount persistent encrypted gp3 data EBS volume
mkdir -p "$${DATA_MOUNT}"
DATA_DEV=""
for candidate in /dev/nvme1n1 /dev/xvdf /dev/sdf; do
  if [ -b "$candidate" ]; then
    DATA_DEV="$candidate"
    break
  fi
done

if [ -n "$DATA_DEV" ]; then
  if ! blkid "$DATA_DEV" >/dev/null 2>&1; then
    mkfs.ext4 -F -L finguard-data "$DATA_DEV"
  fi
  UUID=$(blkid -s UUID -o value "$DATA_DEV")
  if ! grep -q "$UUID" /etc/fstab; then
    echo "UUID=$UUID $${DATA_MOUNT} ext4 defaults,nofail 0 2" >> /etc/fstab
  fi
  mountpoint -q "$${DATA_MOUNT}" || mount "$${DATA_MOUNT}"
fi

mkdir -p "$${DATA_MOUNT}/mysql" "$${DATA_MOUNT}/mlruns" "$${DATA_MOUNT}/backups" "$${APP_DIR}"

# 6. Helper script to refresh runtime .env from AWS SSM Parameter Store (SecureString)
cat <<EOF > "$${APP_DIR}/sync-ssm-env.sh"
#!/usr/bin/env bash
set -euo pipefail
umask 077
ENV_FILE="$${APP_DIR}/.env"
TMP_FILE="$${APP_DIR}/.env.tmp"
PREFIX="/$${PROJECT_NAME}/$${ENVIRONMENT}/"

cat <<HEADER > "\$TMP_FILE"
# Auto-generated from AWS SSM Parameter Store (\$PREFIX)
ENVIRONMENT=$${ENVIRONMENT}
AWS_REGION=$${AWS_REGION}
S3_BUCKET_NAME=$${S3_BUCKET}
CLOUDWATCH_LOG_GROUP=$${LOG_GROUP}
DOCKERHUB_OWNER=$${DOCKERHUB_OWNER}
HEADER

aws ssm get-parameters-by-path \
  --region "$${AWS_REGION}" \
  --path "\$PREFIX" \
  --with-decryption \
  --recursive \
  --query 'Parameters[*].[Name,Value]' \
  --output text | while IFS=\$'\t' read -r key value; do
    short_key="\${key#\$PREFIX}"
    short_key="\${short_key^^}"
    short_key="\${short_key//\//_}"
    printf '%s=%s\n' "\$short_key" "\$value" >> "\$TMP_FILE"
done

mv "\$TMP_FILE" "\$ENV_FILE"
chmod 600 "\$ENV_FILE"
EOF
chmod 700 "$${APP_DIR}/sync-ssm-env.sh"

# 7. Create systemd service unit for graceful stack startup on reboot
cat <<EOF > /etc/systemd/system/finguard.service
[Unit]
Description=FinGuard AI Sandbox Docker Compose Stack
Requires=docker.service
After=docker.service network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=$${APP_DIR}
ExecStartPre=$${APP_DIR}/sync-ssm-env.sh
ExecStart=/usr/bin/docker compose -f compose.yaml up -d --remove-orphans
ExecStop=/usr/bin/docker compose -f compose.yaml down
TimeoutStartSec=300

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable finguard.service

echo "[finguard-bootstrap] Bootstrap complete. Ready for SSM-driven CI/CD deployment."
