# Incident Response Runbook

## Severity Classification & First Actions

| Severity | Trigger Examples | Immediate Action |
|---|---|---|
| **SEV-1 (Critical)** | Suspected cross-tenant data leak, compromised API key/secret, audit chain verification failure (`chain_valid: false`), accidental live Paystack credential entry | Revoke affected sessions/API keys immediately, verify `GET /api/v1/audit-logs/verify-integrity`, preserve logs, rotate SSM Parameter Store secrets |
| **SEV-2 (High)** | MySQL unreachable (`/health/ready` 503), ML model checksum mismatch forcing sustained fallback, RabbitMQ/outbox backlog >1,000 events | Inspect `docker compose ps` & `/api/v1/health/ready`, verify `finguard_ml_fallback_total` metric, inspect `dead_letter_events`, restart or roll back failing worker |
| **SEV-3 (Medium)** | Redis cache unavailable (scoring automatically degrades to MySQL velocity queries), feature drift `CRITICAL` (PSI >= 0.25) | Restore Redis container, review Model Monitoring PSI/KS charts, schedule retraining with verified investigation fraud labels |

## Triage Diagnostics Commands

```powershell
# Check live dependency readiness (MySQL, Redis, Outbox lag, ML artifact status)
Invoke-RestMethod http://127.0.0.1:8088/api/v1/health/ready

# Inspect structured JSON logs with correlation IDs
docker compose logs --tail=200 finguard-backend finguard-outbox finguard-worker

# Verify tamper-evident audit chain integrity for an organization
# GET /api/v1/audit-logs/verify-integrity (requires COMPLIANCE_OFFICER, AUDITOR, or ADMIN)
```

## Secret Rotation Procedure

1. Update compromised `SecureString` parameter under `/finguard-ai/sandbox/*` in AWS SSM Parameter Store.
2. Execute `/opt/finguard-ai/sync-ssm-env.sh` via SSM Run Command.
3. Restart backend & worker containers (`docker compose up -d --force-recreate finguard-backend finguard-worker finguard-outbox`).
4. Revoke active browser sessions in `user_sessions` if `SESSION_SECRET_KEY` was rotated.
