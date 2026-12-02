# Security Architecture & STRIDE Threat Model

## Defense-in-Depth Security Controls

FinGuard AI implements layered controls tailored to multi-tenant financial risk intelligence workloads:

1. **Identity & Browser Session Security:**
   - Primary authentication via **OIDC Authorization Code + PKCE** (`Keycloak 26` locally, `Amazon Cognito` in AWS sandbox) with JWKS cryptographic verification.
   - Browser sessions use server-side session IDs stored in `HttpOnly`, `SameSite=Lax` (and `Secure` under TLS) cookies backed by MySQL `user_sessions` + Redis cache. **Zero JWTs or bearer tokens are ever stored in `localStorage` or `sessionStorage`.**
   - Double-submit **CSRF protection** (`X-CSRF-Token` header matched in constant time against CSRF cookie) on every state-changing session request.
   - TOTP MFA enrollment and verification (`pyotp`) supported for privileged roles.
2. **Multi-Tenant Isolation:**
   - Every tenant-scoped endpoint derives `organization_id` exclusively from the verified `AuthenticatedPrincipal` (session or SHA-256 hashed API client key). Client-supplied `organization_id` query/body fields are never trusted for cross-tenant reads or writes.
3. **Maker-Checker Dual Control:**
   - Enforced at BOTH the application layer (`check_maker_checker_distinct`) AND MySQL 8.4 `CHECK` constraints on `risk_policy_versions` (`approved_by <> created_by`) and `fraud_labels` (`verified_by <> submitted_by`), plus ML model promotion and rollback approvals.
4. **External Payment Sandbox Guardrails:**
   - `Settings` and `PaystackTestModeProvider` fail closed at startup and runtime if `sk_live_*` or `pk_live_*` keys are supplied.
   - Inbound Paystack webhooks require constant-time **HMAC-SHA512** (`x-paystack-signature`) validation and idempotent deduplication in `webhook_events`.
5. **Tamper-Evident Auditability & Artifact Integrity:**
   - `audit_logs` maintain a per-organization SHA-256 hash chain (`previous_hash` → `event_hash`) verifiable via `GET /api/v1/audit-logs/verify-integrity`.
   - ML artifacts (`.ubj`, `.joblib`) and investigation evidence files verify SHA-256 checksums before loading or download.
6. **Zero-SSH & Zero-Static-AWS-Keys Cloud Posture:**
   - EC2 security group exposes ONLY HTTPS `443` / HTTP `80` (redirect); SSH `22`, MySQL `3306`, Redis `6379`, and RabbitMQ `5672/15672` are closed publicly.
   - IMDSv2 (`http_tokens = "required"`) enforced; management via AWS SSM; GitHub Actions deploys strictly via **GitHub OIDC** (`sts:AssumeRoleWithWebIdentity`).

## STRIDE Threat Model Matrix

| Threat Category | Attack Surface / Scenario | Mitigation Implemented | Verification Test |
|---|---|---|---|
| **Spoofing (S)** | Stolen browser session / forged JWT / fake Paystack webhook | OIDC+PKCE JWKS validation, opaque `HttpOnly` sessions, Argon2id password hashing, SHA-256 hashed API keys, HMAC-SHA512 webhook verification | `test_security_primitives.py`, `test_financial_integrity_and_security.py` |
| **Tampering (T)** | Modifying audit logs, ML model files, or evidence files on disk | SHA-256 hash-chained `audit_logs` + `/audit-logs/verify-integrity`, SHA-256 verification on ML artifacts before load, SHA-256 recorded on `case_evidence` | `test_ml_pipeline.py`, `test_workflows_and_endpoints.py` |
| **Repudiation (R)** | Risk manager approves own policy or denies publishing rule/model | Dual-control maker-checker (app + MySQL `CHECK` constraints) + immutable versioned `fraud_rule_versions` / `risk_policy_versions` + audit log actor/IP/correlation ID | `test_financial_integrity_and_security.py` |
| **Information Disclosure (I)** | Cross-tenant IDOR reading another bank's transactions, alerts, or evidence | Strict `organization_id = principal.organization_id` predicate on every query; tenant-prefixed private S3/local storage keys (`tenants/{org_id}/...`); PII masked in structured logs | `test_financial_integrity_and_security.py` |
| **Denial of Service (D)** | Transaction ingestion flood, duplicate webhook storm, ML inference stall | Redis sliding-window API rate limiting, `Idempotency-Key` deduplication, bounded `CircuitBreaker` + retries, ML fallback (`0.85 rules + 0.15 baseline`), Nginx payload limits | `test_rules_and_risk_engine.py`, `test_financial_integrity_and_security.py` |
| **Elevation of Privilege (E)** | Viewer/Analyst invoking rule publish, model promotion, or user role escalation | Deny-by-default RBAC (`require_permission(...)`), 9 least-privilege roles with limited scopes (`OWN_ACTIVITY_ONLY`, `ML_EVENTS_ONLY`), CSRF enforcement, non-root containers | `test_financial_integrity_and_security.py`, `test_workflows_and_endpoints.py` |
