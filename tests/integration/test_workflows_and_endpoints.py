"""Comprehensive integration test suite exercising all FinGuard AI API workflows on MySQL 8.4."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select

from app.core.database import dispose_engine, get_session_factory
from app.core.security import hash_secret
from app.core.uuidv7 import generate_uuid7
from app.main import app
from app.modules.identity.infrastructure.models import (
    MembershipRoleModel,
    RoleModel,
    UserModel,
)
from app.modules.organizations.infrastructure.models import (
    OrganizationMembershipModel,
    OrganizationModel,
)
from app.workers.celery_app import MANDATORY_QUEUES, celery_app
from app.workers.tasks import _handle_domain_event_async


@pytest.mark.integration
@pytest.mark.asyncio
async def test_all_domain_workflows_rules_cases_analytics_reports_simulations_and_audit() -> None:
    await dispose_engine()
    factory = get_session_factory()
    suffix = uuid.uuid4().hex[:8]
    pw = "WorkflowPass!2026"
    now = datetime.now(UTC).replace(tzinfo=None)

    async with factory() as session:
        roles = {r.name: r for r in (await session.execute(select(RoleModel))).scalars().all()}
        org = OrganizationModel(
            id=generate_uuid7(),
            name=f"Workflow Bank {suffix}",
            slug=f"workflow-bank-{suffix}",
            status="ACTIVE",
            default_currency="NGN",
            settings_json={"sandbox": True},
        )
        session.add(org)
        await session.flush()

        async def mk(tag: str, role_name: str) -> UserModel:
            email = f"{tag}.{suffix}@wf.finguard.example"
            u = UserModel(
                id=generate_uuid7(),
                identity_subject=f"wf:{email}",
                email=email,
                full_name=f"WF {tag}",
                password_hash=hash_secret(pw),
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

        admin = await mk("admin", "INSTITUTION_ADMIN")
        risk = await mk("risk", "RISK_MANAGER")
        comp = await mk("comp", "COMPLIANCE_OFFICER")
        await session.commit()

    transport = httpx.ASGITransport(app=app)

    # 1. Health & Prometheus metrics
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as pub:
        assert (await pub.get("/api/v1/health/live")).status_code == 200
        ready = await pub.get("/api/v1/health/ready")
        assert ready.status_code == 200
        assert ready.json()["dependencies"]["mysql"]["status"] == "up"
        metrics = await pub.get("/metrics")
        assert metrics.status_code == 200
        assert "http_requests_total" in metrics.text
        assert "transactions_ingested_total" in metrics.text

    # 2. Admin workflows: users, invitations, organizations, api clients, integrations
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as adm:
        r_login = await adm.post("/api/v1/auth/sandbox-login", json={"email": admin.email, "password": pw})
        assert r_login.status_code == 200
        csrf = {"X-CSRF-Token": r_login.json()["csrf_token"]}

        assert (await adm.get("/api/v1/auth/me")).status_code == 200
        assert (await adm.get("/api/v1/organizations")).status_code == 200
        assert (await adm.get(f"/api/v1/organizations/{org.id}")).status_code == 200
        assert (await adm.get("/api/v1/users")).status_code == 200

        r_inv = await adm.post(
            "/api/v1/users/invitations",
            json={"email": f"newuser.{suffix}@wf.finguard.example", "full_name": "Invited Analyst", "roles": ["FRAUD_ANALYST"]},
            headers=csrf,
        )
        assert r_inv.status_code == 201
        invited_id = r_inv.json()["user_id"]
        assert (
            await adm.patch(f"/api/v1/users/{invited_id}/roles", json={"roles": ["AUDITOR"]}, headers=csrf)
        ).status_code == 200

        r_cli = await adm.post("/api/v1/api-clients", json={"name": "WF Client"}, headers=csrf)
        assert r_cli.status_code == 201
        assert (await adm.post(f"/api/v1/api-clients/{r_cli.json()['id']}/rotate", headers=csrf)).status_code == 200

        r_int = await adm.post(
            "/api/v1/integrations",
            json={"provider_code": "PAYSTACK_TEST", "display_name": "Paystack WF"},
            headers=csrf,
        )
        assert r_int.status_code == 201
        assert (await adm.get("/api/v1/integrations")).status_code == 200

    # 3. Risk Manager workflows: Fraud rules, CSV import, Simulations, Alerts, Cases, Analytics, Reports, Audit
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as rm:
        r_login = await rm.post("/api/v1/auth/sandbox-login", json={"email": risk.email, "password": pw})
        csrf = {"X-CSRF-Token": r_login.json()["csrf_token"]}

        # Fraud rule create -> test -> update -> publish
        r_rule = await rm.post(
            "/api/v1/fraud-rules",
            json={
                "code": f"WF_HIGH_AMT_{suffix.upper()[:4]}",
                "name": "WF High Amount",
                "conditions_json": {"field": "amount_minor", "op": "gte", "value": 50000000},
                "weight": 85.0,
                "priority": 10,
                "is_mandatory_override": True,
                "override_recommendation": "DECLINE",
            },
            headers=csrf,
        )
        assert r_rule.status_code == 201
        rule_id = r_rule.json()["id"]
        r_test = await rm.post(
            f"/api/v1/fraud-rules/{rule_id}/test",
            json={"sample_context": {"amount_minor": 50000000}},
            headers=csrf,
        )
        assert r_test.status_code == 200 and r_test.json()["matched"] is True
        assert (await rm.post(f"/api/v1/fraud-rules/{rule_id}/publish", headers=csrf)).status_code == 200
        assert (await rm.get("/api/v1/fraud-rules")).status_code == 200

        # Simulation run generating live scored transactions + alerts
        r_sim = await rm.post(
            "/api/v1/simulations",
            json={"scenario": "ACCOUNT_TAKEOVER_BURST", "count": 4, "seed": 99},
            headers=csrf,
        )
        assert r_sim.status_code == 201
        sim_id = r_sim.json()["id"]
        assert r_sim.json()["processed_count"] == 4
        assert (await rm.get(f"/api/v1/simulations/{sim_id}")).status_code == 200

        # CSV bulk import
        csv_body = (
            "external_reference,customer_reference,amount_minor,currency,channel,occurred_at\n"
            f"CSV-{suffix}-1,CUST-CSV-1,3500000,NGN,MOBILE_BANKING,2026-11-24T01:00:00Z\n"
            f"CSV-{suffix}-2,CUST-CSV-2,75000000,NGN,API,2026-11-24T01:05:00Z\n"
        ).encode()
        r_csv = await rm.post(
            "/api/v1/transactions/import",
            files={"file": ("batch.csv", csv_body, "text/csv")},
            headers=csrf,
        )
        assert r_csv.status_code == 201
        assert r_csv.json()["imported_count"] == 2

        # Transactions list, detail, explanations, customers risk profile
        txns = (await rm.get("/api/v1/transactions")).json()["items"]
        assert len(txns) >= 6
        first_txn = txns[0]
        assert (await rm.get(f"/api/v1/transactions/{first_txn['id']}")).status_code == 200
        assert (await rm.get(f"/api/v1/transactions/{first_txn['id']}/explanations")).status_code == 200
        assert (await rm.get(f"/api/v1/customers/{first_txn['customer_id']}/risk-profile")).status_code == 200

        # Alerts list & acknowledge -> open case -> comment -> resolve -> verify label by 2nd actor
        alerts = (await rm.get("/api/v1/alerts")).json()["items"]
        assert len(alerts) >= 1
        alert_id = alerts[0]["id"]
        assert (await rm.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=csrf)).status_code == 200

        r_case = await rm.post(
            "/api/v1/cases",
            json={"title": "WF ATO Case", "priority": "CRITICAL", "alert_ids": [alert_id]},
            headers=csrf,
        )
        assert r_case.status_code == 201
        case_id = r_case.json()["id"]
        assert (await rm.post(f"/api/v1/cases/{case_id}/assign", json={"assigned_to": str(risk.id)}, headers=csrf)).status_code == 200
        assert (await rm.post(f"/api/v1/cases/{case_id}/comments", json={"comment": "Confirmed ATO signals"}, headers=csrf)).status_code == 201
        r_res = await rm.post(
            f"/api/v1/cases/{case_id}/resolve",
            json={"outcome": "CONFIRMED", "notes": "Confirmed fraud", "submit_fraud_label": True},
            headers=csrf,
        )
        assert r_res.status_code == 200
        lbl_ids = r_res.json()["staged_fraud_label_ids"]
        assert len(lbl_ids) == 1

        # Risk manager CANNOT self-verify their own fraud label (maker-checker!)
        assert (
            await rm.post(
                f"/api/v1/fraud-labels/{lbl_ids[0]}/verify",
                json={"verification_status": "VERIFIED"},
                headers=csrf,
            )
        ).status_code == 403

        # Analytics endpoints
        assert (await rm.get("/api/v1/analytics/overview")).status_code == 200
        assert (await rm.get("/api/v1/analytics/fraud-trends")).status_code == 200
        assert (await rm.get("/api/v1/analytics/risk-distribution")).status_code == 200

        # Reports CSV & PDF download
        r_pdf = await rm.post("/api/v1/reports", json={"report_type": "FRAUD_SUMMARY", "output_format": "PDF", "days": 30}, headers=csrf)
        assert r_pdf.status_code == 201
        dl_pdf = await rm.get(f"/api/v1/reports/{r_pdf.json()['id']}/download")
        assert dl_pdf.status_code == 200 and dl_pdf.content.startswith(b"%PDF")

        r_csv_rep = await rm.post("/api/v1/reports", json={"report_type": "FLAGGED_TRANSACTIONS", "output_format": "CSV", "days": 30}, headers=csrf)
        assert r_csv_rep.status_code == 201
        dl_csv = await rm.get(f"/api/v1/reports/{r_csv_rep.json()['id']}/download")
        assert dl_csv.status_code == 200 and b"transaction_id" in dl_csv.content

        # Audit logs & tamper-evident hash chain verification
        assert (await rm.get("/api/v1/audit-logs")).status_code == 200
        chain = (await rm.get("/api/v1/audit-logs/verify-integrity")).json()
        assert chain["chain_valid"] is True and chain["records_verified"] >= 5

    # Compliance officer independently verifies the staged fraud label!
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as co:
        r_login = await co.post("/api/v1/auth/sandbox-login", json={"email": comp.email, "password": pw})
        csrf_co = {"X-CSRF-Token": r_login.json()["csrf_token"]}
        assert (
            await co.post(
                f"/api/v1/fraud-labels/{lbl_ids[0]}/verify",
                json={"verification_status": "VERIFIED"},
                headers=csrf_co,
            )
        ).status_code == 200

    # Verify all 8 Celery queues configured + idempotent consumer handler deduplicates repeat delivery
    configured_queues = {q.name for q in celery_app.conf.task_queues}
    assert set(MANDATORY_QUEUES).issubset(configured_queues)
    evt_env = {
        "event_id": str(generate_uuid7()),
        "organization_id": str(org.id),
        "event_type": "FraudAlertCreated",
        "data": {"severity": "CRITICAL"},
    }
    first = await _handle_domain_event_async("test_notif_consumer", evt_env)
    second = await _handle_domain_event_async("test_notif_consumer", evt_env)
    assert first["status"] == "PROCESSED"
    assert second["status"] == "DUPLICATE_IGNORED"

    await dispose_engine()
