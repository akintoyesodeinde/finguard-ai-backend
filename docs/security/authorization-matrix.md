# Roles, Permissions & Maker-Checker Authorization Matrix

## 9 Enterprise Roles (Seeded in Migration `0002`, Enforced in `app/modules/identity/domain/rbac.py`)

Authorization is strictly **deny-by-default** via `AuthenticatedPrincipal` and FastAPI dependency `require_permission(PermissionCode.*)`.

| Role Name (`RoleName`) | Primary Persona | Transactions | Alerts & Cases | Rules & Policies | ML & Drift | Audit Logs Scope | Admin / Orgs / API Keys |
|---|---|---|---|---|---|---|---|
| `PLATFORM_SUPER_ADMIN` | FinGuard Platform Operator | Read / Ingest / Rescore | Full | Full | Full | Full | Full (Tenant Onboarding + Global Users) |
| `INSTITUTION_ADMIN` | Bank / Fintech Tenant Admin | Read / Ingest | Read / Manage | Read / Draft | Read | Full (Tenant) | Tenant Users, Invitations, Integrations, API Keys |
| `RISK_MANAGER` | Head of Fraud Risk | Read / Rescore | Full | Configure Rules & Approve Policies | Approve Promotion / Rollback | Full (Tenant) | Read |
| `FRAUD_ANALYST` | Fraud Operations Analyst | Read | Read, Acknowledge, Open Case, Comment, Evidence, Resolve | Read | Read | `OWN_ACTIVITY_ONLY` | None |
| `COMPLIANCE_OFFICER` | Regulatory & AML Officer | Read | Read / Escalate / Verify Labels | Approve Policies | Read | Full (Tenant + Integrity Verify) + Reports | None |
| `ML_ENGINEER` | Data Scientist / MLOps | Read (Features) | Read | Read | Train, Register, Evaluate, Stage, Drift | `ML_EVENTS_ONLY` | None |
| `AUDITOR` | Internal / External Auditor | Read-Only | Read-Only | Read-Only | Read-Only | Full Read-Only + Integrity Verify + Reports | None |
| `INTEGRATION_CLIENT` | Machine-to-Machine API Client | `POST /transactions` + Read Own | None | None | None | None | None |
| `DEMO_VIEWER` | Read-Only Sandbox Evaluator | Read-Only | Read-Only | Read-Only | Read-Only | Read-Only (No Mutations) | None |

## Enforced Maker-Checker Dual-Control Actions

| Sensitive Action | Maker (Creator / Submitter) | Checker (Approver / Verifier) | Enforcement Layer |
|---|---|---|---|
| Risk Policy Version Approval | Risk Manager / Institution Admin creating draft policy version | Distinct Risk Manager / Compliance Officer (`approver_id != created_by`) | Application (`MakerCheckerViolationError` HTTP 403) + MySQL `CHECK (approved_by IS NULL OR approved_by <> created_by)` |
| ML Model Promotion / Rollback | ML Engineer registering/staging model version | Distinct Risk Manager / Platform Super Admin (`approver_id != deployed_by`) | Application (`check_maker_checker_distinct`) + `ml_model_deployments` audit record |
| Ground-Truth Fraud Label Verification | Fraud Analyst resolving investigation case (`PENDING_VERIFICATION`) | Distinct Compliance Officer / Risk Manager (`verified_by != submitted_by`) | Application + MySQL `CHECK (verified_by IS NULL OR verified_by <> submitted_by)` |
