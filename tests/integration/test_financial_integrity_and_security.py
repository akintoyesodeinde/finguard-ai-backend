"""Real MySQL 8.4 + Redis + HTTPX integration, financial integrity, concurrency & cross-tenant security tests.

Verifies all mandatory Section 26.1 & 26.2 criteria against live MySQL 8.4 LTS (zero SQLite mocks):
- Duplicate transaction ingestion & concurrent simultaneous duplicate requests (0 duplicate commits)
- Conflicting idempotency payload -> HTTP 409 Conflict (RFC 9457)
- Historical risk assessment preservation on rescore
- Transactional outbox persistence & duplicate consumer event deduplication
- Cross-tenant transaction, alert, case, evidence & report isolation (0 cross-tenant leaks)
- Unauthorized access, expired sessions, unauthorized role/rule/model mutations
- Maker-checker enforcement (risk policy activation & ML model promotion)
- Demo Viewer read-only restriction
- Paystack HMAC-SHA512 webhook verification & duplicate webhook idempotency
- ML unavailable fallback (never silently returns LOW/ALLOW)
- EXPLAIN index verification on core queries
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select, text

from app.core.database import dispose_engine, get_session_factory
from app.core.security import hash_secret
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.messaging.models import OutboxEventModel
from app.infrastructure.messaging.outbox import claim_event_for_consumer
from app.main import app
from app.modules.identity.infrastructure.models import (
    ApiClientModel,
    MembershipRoleModel,
    RoleModel,
    UserModel,
    UserSessionModel,
)
from app.modules.integrations.infrastructure.models import (
    OrganizationIntegrationModel,
    PaymentProviderModel,
)
from app.modules.machine_learning.infrastructure.models import (
    MLModelModel,
    MLModelVersionModel,
)
from app.modules.organizations.infrastructure.models import (
    OrganizationMembershipModel,
    OrganizationModel,
)
from app.modules.transactions.application.service import ingest_transaction_idempotent
from app.modules.transactions.infrastructure.models import TransactionModel


@pytest.fixture(scope="module")
def anyio_backend() -> str:
    return "asyncio"


async def _login_cookie_client(
    client: httpx.AsyncClient, email: str, password: str
) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/sandbox-login",
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200, f"Login failed for {email}: {resp.text}"
    csrf = resp.json()["csrf_token"]
    return {"X-CSRF-Token": csrf}


async def _provision_two_test_tenants() -> dict[str, object]:
    """Create two isolated test organizations and role-specific actors directly in MySQL 8.4."""
    await dispose_engine()
    factory = get_session_factory()
    pw = "TestPass!2026Secure"
    pw_hash = hash_secret(pw)
    suffix = uuid.uuid4().hex[:8]
    now = datetime.now(UTC).replace(tzinfo=None)

    async with factory() as session:
        roles = {
            r.name: r for r in (await session.execute(select(RoleModel))).scalars().all()
        }
        paystack_prov = (
            await session.execute(
                select(PaymentProviderModel).where(PaymentProviderModel.provider_code == "PAYSTACK_TEST")
            )
        ).scalar_one()

        org_a = OrganizationModel(
            id=generate_uuid7(),
            name=f"Tenant Alpha {suffix}",
            slug=f"tenant-alpha-{suffix}",
            status="ACTIVE",
            default_currency="NGN",
            settings_json={"test": True},
        )
        org_b = OrganizationModel(
            id=generate_uuid7(),
            name=f"Tenant Beta {suffix}",
            slug=f"tenant-beta-{suffix}",
            status="ACTIVE",
            default_currency="NGN",
            settings_json={"test": True},
        )
        session.add_all([org_a, org_b])
        await session.flush()

        async def make_user(tag: str, org: OrganizationModel, role_name: str) -> UserModel:
            email = f"{tag}.{suffix}@test.finguard.example"
            u = UserModel(
                id=generate_uuid7(),
                identity_subject=f"test:{email}",
                email=email,
                full_name=f"Test {tag}",
                password_hash=pw_hash,
                status="ACTIVE",
            )
            session.add(u)
            await session.flush()
            m = OrganizationMembershipModel(
                id=generate_uuid7(),
                organization_id=org.id,
                user_id=u.id,
                status="ACTIVE",
                joined_at=now,
            )
            session.add(m)
            await session.flush()
            session.add(MembershipRoleModel(membership_id=m.id, role_id=roles[role_name].id))
            return u

        admin_a = await make_user("admin_a", org_a, "INSTITUTION_ADMIN")
        risk_a = await make_user("risk_a", org_a, "RISK_MANAGER")
        risk2_a = await make_user("risk2_a", org_a, "RISK_MANAGER")
        analyst_a = await make_user("analyst_a", org_a, "FRAUD_ANALYST")
        ml_a = await make_user("ml_a", org_a, "ML_ENGINEER")
        demo_a = await make_user("demo_a", org_a, "DEMO_VIEWER")
        admin_b = await make_user("admin_b", org_b, "INSTITUTION_ADMIN")
        risk_b = await make_user("risk_b", org_b, "RISK_MANAGER")

        # API client for org A
        api_prefix = f"fg_t_{suffix}"
        api_secret = f"sec_{suffix}_very_secure_token"
        api_client = ApiClientModel(
            id=generate_uuid7(),
            organization_id=org_a.id,
            name="Test Ingestion Client A",
            client_key_prefix=api_prefix,
            credential_reference=f"test/{api_prefix}",
            secret_hash=hash_secret(api_secret),
            scopes_json=["transactions:ingest", "transactions:read"],
            status="ACTIVE",
        )
        session.add(api_client)

        # Paystack test integration for org A
        webhook_secret = f"whsec_test_{suffix}"
        integ_a = OrganizationIntegrationModel(
            id=generate_uuid7(),
            organization_id=org_a.id,
            provider_id=paystack_prov.id,
            provider_code="PAYSTACK_TEST",
            environment="SANDBOX_TEST",
            display_name="Paystack Test A",
            webhook_secret_ref=webhook_secret,
            api_key_ref="sk_test_mock_key",
            config_json={},
            status="ACTIVE",
        )
        session.add(integ_a)

        # Candidate ML model proposed by ml_a for maker-checker promotion test
        model = (
            await session.execute(select(MLModelModel).limit(1))
        ).scalar_one_or_none()
        if model is None:
            model = MLModelModel(
                id=generate_uuid7(),
                name=f"test-xgb-{suffix}",
                model_type="XGBOOST",
                description="Test model",
            )
            session.add(model)
            await session.flush()

        candidate_mv = MLModelVersionModel(
            id=generate_uuid7(),
            organization_id=org_a.id,
            model_id=model.id,
            version=f"test-cand-{suffix}",
            artifact_uri="ml/artifacts/xgboost_v1.0.0.ubj",
            artifact_checksum="a" * 64,
            feature_version="v1.0.0",
            status="CANDIDATE",
            proposed_by=ml_a.id,
        )
        session.add(candidate_mv)

        await session.commit()
        return {
            "password": pw,
            "suffix": suffix,
            "org_a": org_a.id,
            "org_b": org_b.id,
            "admin_a": admin_a.email,
            "risk_a": risk_a.email,
            "risk2_a": risk2_a.email,
            "analyst_a": analyst_a.email,
            "ml_a": ml_a.email,
            "demo_a": demo_a.email,
            "admin_b": admin_b.email,
            "risk_b": risk_b.email,
            "api_bearer_a": f"{api_prefix}.{api_secret}",
            "api_client_id_a": api_client.id,
            "integration_id_a": integ_a.id,
            "webhook_secret_a": webhook_secret,
            "candidate_mv_id": candidate_mv.id,
            "analyst_a_id": analyst_a.id,
        }


@pytest.mark.integration
@pytest.mark.security
@pytest.mark.asyncio
async def test_full_financial_integrity_idempotency_security_and_webhooks() -> None:
    if os.getenv("SKIP_MYSQL_INTEGRATION") == "1":
        pytest.skip("MySQL integration explicitly skipped")

    env = await _provision_two_test_tenants()
    pw = str(env["password"])
    suffix = str(env["suffix"])
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Unauthenticated access must return 401 RFC 9457 Problem Details
        r_unauth = await client.get("/api/v1/transactions")
        assert r_unauth.status_code == 401
        assert r_unauth.headers["content-type"].startswith("application/problem+json")

        # 2. Real-time transaction ingestion with API Client Bearer + Idempotency-Key
        txn_payload = {
            "external_reference": f"INT-TXN-{suffix}-001",
            "customer_reference": f"CUST-INT-{suffix}",
            "amount_minor": 95_000_000,
            "currency": "NGN",
            "transaction_type": "TRANSFER",
            "channel": "API",
            "country": "GB",
            "device_reference": "unfamiliar-device-001",
            "beneficiary_reference": "MULE-BEN-9001",
            "occurred_at": "2026-11-24T02:00:00Z",
        }
        headers_api = {
            "Authorization": f"Bearer {env['api_bearer_a']}",
            "Idempotency-Key": f"idem-{suffix}-001",
        }
        r1 = await client.post("/api/v1/transactions", json=txn_payload, headers=headers_api)
        assert r1.status_code == 201, r1.text
        body1 = r1.json()
        assert body1["status"] == "SCORED"
        assert body1["risk_assessment"]["is_advisory"] is True
        txn_id = body1["transaction_id"]

        # 3. Identical idempotent replay returns same transaction without duplicating
        r2 = await client.post("/api/v1/transactions", json=txn_payload, headers=headers_api)
        assert r2.status_code == 201
        assert r2.json()["transaction_id"] == txn_id

        # 4. Conflicting payload with same Idempotency-Key -> HTTP 409 Conflict
        mutated = {**txn_payload, "amount_minor": 99_000_000}
        r_conflict = await client.post("/api/v1/transactions", json=mutated, headers=headers_api)
        assert r_conflict.status_code == 409

        # 5. Concurrent simultaneous duplicate requests -> ZERO duplicate committed rows
        concurrent_payload = {
            **txn_payload,
            "external_reference": f"CONC-TXN-{suffix}",
        }
        conc_headers = {
            "Authorization": f"Bearer {env['api_bearer_a']}",
            "Idempotency-Key": f"idem-conc-{suffix}",
        }
        conc_responses = await asyncio.gather(
            *[
                client.post("/api/v1/transactions", json=concurrent_payload, headers=conc_headers)
                for _ in range(5)
            ]
        )
        assert all(r.status_code in {201, 202} for r in conc_responses)

        async with get_session_factory()() as verify_sess:
            cnt = (
                await verify_sess.execute(
                    select(func.count(TransactionModel.id)).where(
                        TransactionModel.organization_id == env["org_a"],
                        TransactionModel.external_reference == f"CONC-TXN-{suffix}",
                    )
                )
            ).scalar_one()
            assert cnt == 1, f"Expected exactly 1 committed txn under concurrency, got {cnt}"

            # Verify outbox events persisted atomically
            outbox_cnt = (
                await verify_sess.execute(
                    select(func.count(OutboxEventModel.id)).where(
                        OutboxEventModel.organization_id == env["org_a"]
                    )
                )
            ).scalar_one()
            assert outbox_cnt >= 2

            # Verify consumer event deduplication
            evt_uuid = generate_uuid7()
            assert await claim_event_for_consumer(verify_sess, consumer_name="test_c", event_id=evt_uuid) is True
            assert await claim_event_for_consumer(verify_sess, consumer_name="test_c", event_id=evt_uuid) is False
            await verify_sess.commit()

            # Verify EXPLAIN uses our tenant index on transactions
            explain_rows = (
                await verify_sess.execute(
                    text(
                        "EXPLAIN SELECT id, amount_minor FROM transactions "
                        "WHERE organization_id = UNHEX(:oid) ORDER BY occurred_at DESC LIMIT 20"
                    ),
                    {"oid": env["org_a"].hex},
                )
            ).all()
            assert explain_rows and any("ix_txns_org" in str(r) or "uq_transactions" in str(r) for r in explain_rows)

        # 6. Historical Risk Assessment preservation on rescore (Risk Manager A)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as risk_client:
            csrf_risk = await _login_cookie_client(risk_client, str(env["risk_a"]), pw)
            r_rescore = await risk_client.post(
                f"/api/v1/transactions/{txn_id}/rescore", headers=csrf_risk
            )
            assert r_rescore.status_code == 201, r_rescore.text
            r_hist = await risk_client.get(f"/api/v1/transactions/{txn_id}/risk-assessments")
            assert r_hist.status_code == 200
            assert len(r_hist.json()["items"]) == 2

            # Create case & evidence in Org A
            r_case = await risk_client.post(
                "/api/v1/cases",
                json={"title": "Org A Investigation", "priority": "HIGH"},
                headers=csrf_risk,
            )
            assert r_case.status_code == 201
            case_a_id = r_case.json()["id"]

            r_ev = await risk_client.post(
                f"/api/v1/cases/{case_a_id}/evidence",
                files={"file": ("evidence.txt", b"forensic log proof", "text/plain")},
                headers=csrf_risk,
            )
            assert r_ev.status_code == 201
            ev_a_id = r_ev.json()["id"]

            # Create report in Org A
            r_rep = await risk_client.post(
                "/api/v1/reports",
                json={"report_type": "FRAUD_SUMMARY", "output_format": "PDF", "days": 30},
                headers=csrf_risk,
            )
            assert r_rep.status_code == 201
            rep_a_id = r_rep.json()["id"]

            # Maker-checker: risk_a creates risk policy, CANNOT self-activate -> 403!
            r_pol = await risk_client.post(
                "/api/v1/risk-policies",
                json={"name": f"Policy MC {suffix}"},
                headers=csrf_risk,
            )
            assert r_pol.status_code == 201
            pol_id = r_pol.json()["id"]
            r_self_act = await risk_client.post(
                f"/api/v1/risk-policies/{pol_id}/activate", headers=csrf_risk
            )
            assert r_self_act.status_code == 403

            # Maker-checker: risk_a CAN promote model proposed by ml_a!
            r_prom = await risk_client.post(
                f"/api/v1/ml/model-versions/{env['candidate_mv_id']}/promote",
                json={"environment": "SANDBOX"},
                headers=csrf_risk,
            )
            assert r_prom.status_code == 200

        # Second Risk Manager CAN activate policy created by risk_a
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as risk2_client:
            csrf_r2 = await _login_cookie_client(risk2_client, str(env["risk2_a"]), pw)
            r_act = await risk2_client.post(
                f"/api/v1/risk-policies/{pol_id}/activate", headers=csrf_r2
            )
            assert r_act.status_code == 200

        # 7. CROSS-TENANT ISOLATION TESTS (Tenant B MUST NOT access Org A transactions, cases, evidence, reports, or forge header!)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as tenant_b_client:
            await _login_cookie_client(tenant_b_client, str(env["risk_b"]), pw)
            assert (await tenant_b_client.get(f"/api/v1/transactions/{txn_id}")).status_code == 404
            assert (await tenant_b_client.get(f"/api/v1/cases/{case_a_id}")).status_code == 404
            assert (
                await tenant_b_client.get(f"/api/v1/cases/{case_a_id}/evidence/{ev_a_id}/download")
            ).status_code == 404
            assert (
                await tenant_b_client.get(f"/api/v1/reports/{rep_a_id}/download")
            ).status_code == 404
            # Forged X-Organization-ID header pointing to Org A must be rejected with 403!
            r_forge = await tenant_b_client.get(
                "/api/v1/transactions",
                headers={"X-Organization-ID": str(env["org_a"])},
            )
            assert r_forge.status_code == 403

        # 8. RBAC & Demo Viewer restriction tests
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as demo_client:
            csrf_demo = await _login_cookie_client(demo_client, str(env["demo_a"]), pw)
            assert (await demo_client.get("/api/v1/analytics/overview")).status_code == 200
            assert (
                await demo_client.post(
                    "/api/v1/fraud-rules",
                    json={"code": "HACK_RULE", "name": "Bad", "conditions_json": {"field": "amount_minor", "op": "gt", "value": 1}},
                    headers=csrf_demo,
                )
            ).status_code == 403
            assert (
                await demo_client.post(
                    "/api/v1/simulations", json={"scenario": "NORMAL_TRAFFIC", "count": 2}, headers=csrf_demo
                )
            ).status_code == 403

        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ml_client:
            csrf_ml = await _login_cookie_client(ml_client, str(env["ml_a"]), pw)
            # ML Engineer cannot promote models or publish fraud rules or change user roles
            assert (
                await ml_client.post(
                    f"/api/v1/ml/model-versions/{env['candidate_mv_id']}/promote",
                    json={"environment": "SANDBOX"},
                    headers=csrf_ml,
                )
            ).status_code == 403
            assert (
                await ml_client.patch(
                    f"/api/v1/users/{env['analyst_a_id']}/roles",
                    json={"roles": ["INSTITUTION_ADMIN"]},
                    headers=csrf_ml,
                )
            ).status_code == 403

        # 9. Expired session rejection
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as exp_client:
            await _login_cookie_client(exp_client, str(env["analyst_a"]), pw)
            async with get_session_factory()() as s:
                user_sessions = (await s.execute(select(UserSessionModel))).scalars().all()
                for us in user_sessions:
                    us.expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=5)
                await s.commit()
            assert (await exp_client.get("/api/v1/auth/me")).status_code == 401

        # 10. Paystack Test Mode HMAC-SHA512 webhook verification & duplicate delivery deduplication
        psk_payload = {
            "event": "charge.success",
            "data": {
                "id": 987654321,
                "reference": f"PSK-REF-{suffix}",
                "amount": 45000000,
                "currency": "NGN",
                "channel": "card",
                "paid_at": "2026-11-24T03:00:00Z",
                "customer": {"customer_code": f"CUS_{suffix}"},
                "authorization": {"country_code": "NG"},
            },
        }
        raw_psk = json.dumps(psk_payload).encode("utf-8")
        bad_resp = await client.post(
            f"/api/v1/webhooks/paystack/{env['integration_id_a']}",
            content=raw_psk,
            headers={"Content-Type": "application/json", "X-Paystack-Signature": "deadbeef"},
        )
        assert bad_resp.status_code == 401

        valid_sig = hmac.new(
            str(env["webhook_secret_a"]).encode("utf-8"), raw_psk, hashlib.sha512
        ).hexdigest()
        good_resp = await client.post(
            f"/api/v1/webhooks/paystack/{env['integration_id_a']}",
            content=raw_psk,
            headers={"Content-Type": "application/json", "X-Paystack-Signature": valid_sig},
        )
        assert good_resp.status_code == 200, good_resp.text
        assert good_resp.json()["duplicate"] is False
        assert good_resp.json()["scoring_result"]["status"] == "SCORED"

        dup_resp = await client.post(
            f"/api/v1/webhooks/paystack/{env['integration_id_a']}",
            content=raw_psk,
            headers={"Content-Type": "application/json", "X-Paystack-Signature": valid_sig},
        )
        assert dup_resp.status_code == 200
        assert dup_resp.json()["duplicate"] is True

        # 11. Resilience fault-injection: ML unavailable -> approved RULES_ONLY_REVIEW (never ALLOW)
        async with get_session_factory()() as fault_sess:
            fb_res, fb_code = await ingest_transaction_idempotent(
                fault_sess,
                organization_id=env["org_a"],
                api_client_id=env["api_client_id_a"],
                idempotency_key=f"fault-ml-{suffix}",
                payload={
                    **txn_payload,
                    "external_reference": f"FAULT-ML-{suffix}",
                    "amount_minor": 100_000,
                    "country": "NG",
                },
                force_ml_unavailable=True,
            )
            assert fb_code == 201
            assert fb_res["risk_assessment"]["scoring_mode"] == "RULES_ONLY_FALLBACK"
            assert fb_res["risk_assessment"]["recommendation"] == "REVIEW"

    await dispose_engine()
