# Rollback Runbook

## 1. Automated Container Rollback (CI/CD)

`infrastructure/deployment/deploy-lock.sh` preserves the previously healthy `BACKEND_IMAGE` and `FRONTEND_IMAGE` references in `/opt/finguard-ai/.deployed-images.env`. If `/api/v1/health/ready` fails 20 consecutive health probes (60 seconds), the script automatically restores the previous container tags and exits non-zero so GitHub Actions flags the deployment as failed.

## 2. Manual Application Rollback via AWS SSM

```bash
# Start interactive SSM session (no SSH required)
aws ssm start-session --target <ec2-instance-id> --profile finguard-sandbox

# Roll back backend to a previously verified immutable SHA tag
sudo /opt/finguard-ai/infrastructure/deployment/deploy-lock.sh \
  backend akintoyesodeinde/finguard-ai-backend:sha-<previous-good-sha>
```

## 3. ML Model Instant Rollback (Maker-Checker)

If a newly promoted model exhibits elevated false positives or latency regressions:
1. Navigate to **Model Registry** (`/ml/models`) or call `POST /api/v1/ml/models/{previous_version_id}/rollback` with a distinct approver (`RISK_MANAGER` or `PLATFORM_SUPER_ADMIN`).
2. FinGuard AI verifies the target artifact's SHA-256 checksum, reloads the model into `FraudMLInferenceEngine`, updates `ml_model_deployments`, and appends an immutable `ML_MODEL_ROLLED_BACK` audit event.

## 4. Database Schema Rollback Policy

- Prefer **forward-fix migrations** over destructive `alembic downgrade` on populated tables.
- Only run `alembic downgrade -1` if a freshly deployed migration introduced an error and no irreversible data transformation occurred, **always after taking a consistent logical backup** via `scripts/backup_mysql.py`.
