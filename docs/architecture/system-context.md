# C4 Level 1 — System Context Architecture

## Purpose & Boundaries

**FinGuard AI** is a multi-tenant Financial Fraud Detection, Machine Learning, and Risk Intelligence Platform operating in **controlled SANDBOX advisory mode**. It ingests simulated financial transactions from institutional clients and Paystack Test Mode webhooks, computes behavioral features, evaluates configurable fraud detection rules and explainable ML models, persists immutable risk decisions in MySQL 8.4 LTS, and exposes an operational investigation dashboard.

> [!IMPORTANT]
> FinGuard AI is a **risk intelligence platform**, never a core banking or payment execution system. It never debits real accounts, transfers funds, reverses live payments, or accepts live payment provider credentials (`sk_live_*` keys are rejected fail-closed at startup and API validation).

## System Context Diagram (C4 L1)

```mermaid
flowchart TB
    subgraph ExternalUsers["Institutional & Platform Users"]
        Analyst["Fraud Analyst / Senior Analyst\n(Alert Triage & Case Investigation)"]
        RiskMgr["Risk Manager\n(Rules, Policies & Maker-Checker)"]
        MLEng["ML Engineer\n(Training, Evaluation & Drift)"]
        Compliance["Compliance Officer & Auditor\n(Hash-Chained Audit & Reports)"]
        Admin["Org Admin & Platform Super Admin\n(Tenants, RBAC & API Clients)"]
    end

    subgraph ExternalSystems["External Sandbox Systems"]
        ClientAPI["Simulated Fintech / Bank Core\n(REST API Client w/ Bearer Token + Idempotency-Key)"]
        Paystack["Paystack Test Mode\n(Sandbox Webhooks w/ HMAC-SHA512)"]
        IdP["OIDC Identity Provider\n(Keycloak Locally / Amazon Cognito in AWS)"]
        SMTP["SMTP Notification Sink\n(Mailpit Locally / SES Sandbox)"]
        AWS["AWS Services\n(Private S3, SSM Parameter Store, CloudWatch)"]
    end

    FinGuard["FinGuard AI Platform\n(Multi-Tenant Risk Intelligence & Explainable Fraud ML)"]

    Analyst -->|"HTTPS (HttpOnly Session + CSRF)"| FinGuard
    RiskMgr -->|"HTTPS (HttpOnly Session + CSRF)"| FinGuard
    MLEng -->|"HTTPS (HttpOnly Session + CSRF)"| FinGuard
    Compliance -->|"HTTPS (HttpOnly Session + CSRF)"| FinGuard
    Admin -->|"HTTPS (HttpOnly Session + CSRF)"| FinGuard

    ClientAPI -->|"POST /api/v1/transactions (Bearer + Idempotency-Key)"| FinGuard
    Paystack -->|"POST /api/v1/webhooks/paystack (x-paystack-signature)"| FinGuard
    FinGuard -->|"OIDC Authorization Code + PKCE (JWKS Verification)"| IdP
    FinGuard -->|"Alert & Investigation Emails"| SMTP
    FinGuard -->|"ML Artifacts, Evidence, Reports, Backups & Logs"| AWS
```

## Trust Boundaries

| Boundary | Enforcement Mechanism |
|---|---|
| Public Internet → Edge Proxy | Nginx TLS termination (HTTPS 443 / HTTP 80 redirect only); zero public database, cache, broker, or SSH ports |
| Browser → API | `HttpOnly`, `SameSite=Lax`, `Secure` (in TLS envs) server-side sessions backed by MySQL/Redis + double-submit CSRF header (`X-CSRF-Token`) |
| API Clients → Transaction Ingestion | SHA-256 hashed Bearer tokens scoped strictly to a single `organization_id` + mandatory `Idempotency-Key` |
| Paystack Test Mode → Webhooks | Constant-time HMAC-SHA512 verification against `PAYSTACK_WEBHOOK_SECRET` + event deduplication in `webhook_events` |
| Tenant A ↔ Tenant B | Mandatory `organization_id` filtering derived exclusively from verified server-side auth context (`AuthenticatedPrincipal`) |
