# Multi-Tenant Isolation & Data Segregation Standard

## Tenant Boundary Guarantees

1. **Derived Tenant Context Only:** Every authenticated request resolves `principal.organization_id` from server-side state (`user_sessions.organization_id` or `api_clients.organization_id`). Any request body or query parameter attempting to spoof another tenant's `organization_id` is ignored or rejected with `403 Forbidden` / `404 Not Found`.
2. **Database-Level Tenant Keys & Composite Indexes:** Every tenant-owned MySQL table stores `organization_id BINARY(16) NOT NULL` as the leading column in composite uniqueness constraints (e.g., `(organization_id, external_reference)` on `transactions`, `(organization_id, api_client_id, idempotency_key)` on `idempotency_keys`, `(organization_id, rule_code)` on `fraud_rules`).
3. **Redis Cache Namespace Isolation:** Every cache key and sliding-window velocity counter is strictly prefixed by `finguard:{organization_id}:...` (`app/infrastructure/persistence/redis_cache.py`), preventing cache poisoning or cross-tenant counter leakage.
4. **Object Storage Partitioning:** Evidence files and generated compliance reports are stored under `tenants/{organization_id}/evidence/...` and `tenants/{organization_id}/reports/...` with ownership validated against MySQL metadata before streaming bytes or generating signed downloads.
5. **Automated Cross-Tenant Security Verification:** `tests/integration/test_financial_integrity_and_security.py` explicitly provisions two independent organizations (`Org A` and `Org B`) in MySQL 8.4 and asserts that `Org B` credentials receive `404 Not Found` / `403 Forbidden` when attempting to read or mutate `Org A`'s transactions, alerts, and policies.
