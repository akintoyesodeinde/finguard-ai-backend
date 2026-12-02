"""Deterministic sandbox seeding script supporting both light (5,000 txns) and full (100,000 txns) profiles.

Safety guardrails:
- Operates ONLY when SANDBOX_MODE=true
- Generates credentials dynamically unless SANDBOX_DEMO_PASSWORD is supplied via environment
- Never commits privileged reusable passwords to source control
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import dispose_engine, get_session_factory
from app.core.security import hash_secret, sha256_hex
from app.core.uuidv7 import generate_uuid7
from app.modules.alerts.infrastructure.models import FraudAlertModel
from app.modules.audit.application.service import record_audit_event
from app.modules.customers.infrastructure.models import (
    BeneficiaryModel,
    CustomerDeviceModel,
    CustomerModel,
    CustomerProfileModel,
)
from app.modules.fraud_rules.domain.engine import (
    DEFAULT_SANDBOX_RULES,
    ActiveRuleSpec,
    evaluate_rules,
)
from app.modules.fraud_rules.infrastructure.models import (
    FraudRuleModel,
    FraudRuleVersionModel,
    RuleEvaluationModel,
)
from app.modules.identity.infrastructure.models import (
    ApiClientModel,
    MembershipRoleModel,
    RoleModel,
    UserModel,
)
from app.modules.integrations.infrastructure.models import (
    OrganizationIntegrationModel,
    PaymentProviderModel,
)
from app.modules.investigations.infrastructure.models import (
    CaseAlertModel,
    CaseCommentModel,
    CaseStatusHistoryModel,
    FraudLabelModel,
    InvestigationCaseModel,
)
from app.modules.machine_learning.infrastructure.models import (
    MLDatasetModel,
    MLDriftReportModel,
    MLModelDeploymentModel,
    MLModelMetricModel,
    MLModelModel,
    MLModelVersionModel,
    MLPredictionModel,
    MLTrainingRunModel,
)
from app.modules.organizations.infrastructure.models import (
    OrganizationMembershipModel,
    OrganizationModel,
)
from app.modules.risk_scoring.domain.engine import RiskPolicyConfig, compute_hybrid_risk
from app.modules.risk_scoring.infrastructure.models import (
    RiskAssessmentModel,
    RiskDecisionModel,
    RiskFactorModel,
    RiskPolicyModel,
    RiskPolicyVersionModel,
)
from app.modules.transactions.infrastructure.models import (
    TransactionFeatureModel,
    TransactionMetadataModel,
    TransactionModel,
)
from ml.datasets.synthetic_generator import generate_synthetic_fraud_dataset
from ml.features.pipeline import CORE_FEATURE_NAMES, FEATURE_VERSION
from ml.inference.engine import get_inference_engine
from ml.monitoring.drift import compute_drift_report

ORGANIZATIONS_SPEC = [
    ("FirstMeridian Commercial Bank", "firstmeridian-bank", "COMMERCIAL_BANK", "NGN"),
    ("PayWave Digital Wallet", "paywave-wallet", "DIGITAL_WALLET", "NGN"),
    ("KoraCommerce Payments Sandbox", "koracommerce-pay", "PAYMENT_PROCESSOR", "USD"),
]

# All 6 mandatory demo identities + Demo Viewer + 8 additional multi-tenant users = 15 users
DEMO_USERS_SPEC = [
    ("admin@finguard.example", "Adebayo Okafor (Institution Admin)", "INSTITUTION_ADMIN", [0, 1, 2]),
    ("risk@finguard.example", "Chidinma Eze (Risk Manager)", "RISK_MANAGER", [0, 1, 2]),
    ("analyst@finguard.example", "Tunde Balogun (Fraud Analyst)", "FRAUD_ANALYST", [0, 1]),
    ("compliance@finguard.example", "Zainab Musa (Compliance Officer)", "COMPLIANCE_OFFICER", [0, 1, 2]),
    ("ml@finguard.example", "Kemi Adeyemi (ML Engineer)", "ML_ENGINEER", [0, 1, 2]),
    ("auditor@finguard.example", "Ibrahim Danjuma (Auditor)", "AUDITOR", [0, 1, 2]),
    ("demo@finguard.example", "Portfolio Demo Viewer", "DEMO_VIEWER", [0]),
    ("risk2@finguard.example", "Ngozi Nwosu (Secondary Risk Approver)", "RISK_MANAGER", [0, 1]),
    ("analyst2@finguard.example", "Emeka Obi (Senior Fraud Analyst)", "FRAUD_ANALYST", [0, 2]),
    ("analyst3@finguard.example", "Sadiq Bello (Payments Fraud Analyst)", "FRAUD_ANALYST", [1, 2]),
    ("admin.paywave@finguard.example", "Folake Ogunleye (PayWave Admin)", "INSTITUTION_ADMIN", [1]),
    ("admin.kora@finguard.example", "David Mensah (KoraCommerce Admin)", "INSTITUTION_ADMIN", [2]),
    ("compliance2@finguard.example", "Amina Yusuf (Compliance Reviewer)", "COMPLIANCE_OFFICER", [1, 2]),
    ("ml2@finguard.example", "Samuel Olatunji (MLOps Engineer)", "ML_ENGINEER", [0]),
    ("auditor2@finguard.example", "Grace Chinedu (External Auditor)", "AUDITOR", [1]),
]


async def _register_trained_ml_artifacts(
    session: AsyncSession,
    *,
    primary_org_id: uuid.UUID,
    ml_user_id: uuid.UUID,
    risk_user_id: uuid.UUID,
) -> tuple[MLModelVersionModel | None, dict[str, Any] | None]:
    engine = get_inference_engine()
    engine.load_from_manifest()
    manifest = engine.get_manifest()
    if not manifest:
        return None, None

    ds_meta = manifest["dataset"]
    existing_ds = (
        await session.execute(
            select(MLDatasetModel).where(MLDatasetModel.checksum == ds_meta["checksum"])
        )
    ).scalar_one_or_none()
    if existing_ds is None:
        dataset = MLDatasetModel(
            id=generate_uuid7(),
            organization_id=primary_org_id,
            name=ds_meta["name"],
            source_type="SYNTHETIC",
            version=f"v{manifest['version_tag']}",
            object_key=f"datasets/{ds_meta['name']}.csv",
            checksum=ds_meta["checksum"],
            row_count=ds_meta["row_count"],
            fraud_rate=Decimal(str(ds_meta["fraud_rate"])),
            seed=ds_meta["seed"],
            schema_version=ds_meta["feature_version"],
            metadata_json=manifest["split_sizes"],
        )
        session.add(dataset)
        await session.flush()
    else:
        dataset = existing_ds

    now = datetime.now(UTC).replace(tzinfo=None)
    run = MLTrainingRunModel(
        id=generate_uuid7(),
        organization_id=primary_org_id,
        dataset_id=dataset.id,
        algorithm="BENCHMARK_SUITE",
        mlflow_run_id=manifest["models"]["xgboost"]["mlflow_run_id"],
        hyperparameters_json={"seed": ds_meta["seed"], "models": list(manifest["models"].keys())},
        status="COMPLETED",
        started_by=ml_user_id,
        started_at=now,
        completed_at=now,
    )
    session.add(run)
    await session.flush()

    active_xgb_mv: MLModelVersionModel | None = None
    for key, m_info in manifest["models"].items():
        model = (
            await session.execute(
                select(MLModelModel).where(MLModelModel.name == m_info["model_name"])
            )
        ).scalar_one_or_none()
        if model is None:
            model = MLModelModel(
                id=generate_uuid7(),
                organization_id=None,
                name=m_info["model_name"],
                model_type=m_info["algorithm"],
                description=f"FinGuard AI {m_info['algorithm']} fraud detection model",
            )
            session.add(model)
            await session.flush()

        existing_mv = (
            await session.execute(
                select(MLModelVersionModel).where(
                    MLModelVersionModel.model_id == model.id,
                    MLModelVersionModel.version == m_info["version"],
                )
            )
        ).scalar_one_or_none()
        if existing_mv is not None:
            if key == "xgboost":
                active_xgb_mv = existing_mv
            continue

        is_primary = key == "xgboost"
        mv = MLModelVersionModel(
            id=generate_uuid7(),
            organization_id=primary_org_id,
            model_id=model.id,
            training_run_id=run.id,
            version=m_info["version"],
            artifact_uri=m_info["artifact_path"],
            artifact_checksum=m_info["artifact_checksum"],
            feature_version=manifest["feature_version"],
            mlflow_model_uri=f"runs:/{m_info['mlflow_run_id']}/model",
            status="ACTIVE" if is_primary else "EVALUATED",
            proposed_by=ml_user_id,
            approved_by=risk_user_id if is_primary else None,
            promoted_at=now if is_primary else None,
        )
        session.add(mv)
        await session.flush()

        for mk, mv_val in m_info.get("metrics", {}).items():
            if isinstance(mv_val, (int, float)) and not isinstance(mv_val, bool):
                session.add(
                    MLModelMetricModel(
                        id=generate_uuid7(),
                        model_version_id=mv.id,
                        dataset_split="test",
                        metric_name=mk,
                        metric_value=Decimal(str(round(float(mv_val), 6))),
                    )
                )

        if is_primary:
            active_xgb_mv = mv
            session.add(
                MLModelDeploymentModel(
                    id=generate_uuid7(),
                    organization_id=primary_org_id,
                    model_version_id=mv.id,
                    environment="SANDBOX",
                    deployment_status="ACTIVE",
                    deployed_by=ml_user_id,
                    approved_by=risk_user_id,
                    deployed_at=now,
                )
            )

    return active_xgb_mv, manifest


async def seed_sandbox(profile: str = "light", seed: int = 42) -> dict[str, Any]:
    settings = get_settings()
    if not settings.SANDBOX_MODE:
        raise RuntimeError("Seeding is strictly permitted only in SANDBOX_MODE=true.")

    total_txns = 100_000 if profile == "full" else 5_000
    total_customers = 10_000 if profile == "full" else 500
    target_cases = 100 if profile == "full" else 36
    demo_password = os.getenv("SANDBOX_DEMO_PASSWORD") or f"FinGuard!{secrets.token_hex(4)}"

    factory = get_session_factory()
    async with factory() as session:
        # Idempotency guard: if primary org already has transactions, report existing state
        existing_orgs = (await session.execute(select(OrganizationModel))).scalars().all()
        if existing_orgs:
            print("Sandbox organizations already seeded; skipping duplicate seed.")
            return {"status": "ALREADY_SEEDED", "organizations": len(existing_orgs)}

        role_rows = (await session.execute(select(RoleModel))).scalars().all()
        roles_by_name = {r.name: r for r in role_rows}
        paystack_provider = (
            await session.execute(
                select(PaymentProviderModel).where(PaymentProviderModel.provider_code == "PAYSTACK_TEST")
            )
        ).scalar_one()

        # 1. Create 3 Financial Institutions
        orgs: list[OrganizationModel] = []
        for name, slug, industry, currency in ORGANIZATIONS_SPEC:
            org = OrganizationModel(
                id=generate_uuid7(),
                name=name,
                slug=slug,
                status="ACTIVE",
                industry=industry,
                default_currency=currency,
                settings_json={"sandbox": True, "profile": profile},
            )
            session.add(org)
            orgs.append(org)
        await session.flush()

        # 2. Create 15 Demo Users & Multi-Tenant Memberships
        users_by_email: dict[str, UserModel] = {}
        hashed_pw = hash_secret(demo_password)
        now = datetime.now(UTC).replace(tzinfo=None)
        for email, full_name, role_name, org_indices in DEMO_USERS_SPEC:
            user = UserModel(
                id=generate_uuid7(),
                identity_subject=f"sandbox:{email}",
                email=email,
                full_name=full_name,
                password_hash=hashed_pw,
                mfa_enabled=False,
                is_platform_super_admin=(email == "admin@finguard.example"),
                status="ACTIVE",
            )
            session.add(user)
            users_by_email[email] = user
            await session.flush()

            for oi in org_indices:
                mem = OrganizationMembershipModel(
                    id=generate_uuid7(),
                    organization_id=orgs[oi].id,
                    user_id=user.id,
                    status="ACTIVE",
                    joined_at=now,
                )
                session.add(mem)
                await session.flush()
                session.add(
                    MembershipRoleModel(
                        membership_id=mem.id,
                        role_id=roles_by_name[role_name].id,
                        assigned_by=user.id,
                    )
                )

        admin_user = users_by_email["admin@finguard.example"]
        risk_user = users_by_email["risk@finguard.example"]
        analyst_user = users_by_email["analyst@finguard.example"]
        compliance_user = users_by_email["compliance@finguard.example"]
        ml_user = users_by_email["ml@finguard.example"]

        # 3. Create 16 Active Fraud Rules, Default Risk Policy, Paystack Integration & API Client per Org
        org_rules_specs: dict[uuid.UUID, list[ActiveRuleSpec]] = {}
        org_policy_versions: dict[uuid.UUID, RiskPolicyVersionModel] = {}
        api_tokens_summary: dict[str, str] = {}
        paystack_integrations_summary: dict[str, str] = {}

        for org in orgs:
            specs: list[ActiveRuleSpec] = []
            for r_def in DEFAULT_SANDBOX_RULES:
                rule = FraudRuleModel(
                    id=generate_uuid7(),
                    organization_id=org.id,
                    code=r_def["code"],
                    name=r_def["name"],
                    description=r_def["description"],
                    category=r_def["category"],
                    status="ACTIVE",
                    created_by=risk_user.id,
                )
                session.add(rule)
                await session.flush()
                rv = FraudRuleVersionModel(
                    id=generate_uuid7(),
                    organization_id=org.id,
                    rule_id=rule.id,
                    version=1,
                    conditions_json=r_def["conditions"],
                    weight=r_def["weight"],
                    priority=r_def["priority"],
                    is_mandatory_override=r_def["is_mandatory_override"],
                    override_recommendation=r_def["override_recommendation"],
                    status="ACTIVE",
                    created_by=risk_user.id,
                    approved_by=admin_user.id,
                    published_at=now,
                )
                session.add(rv)
                await session.flush()
                rule.active_version_id = rv.id
                specs.append(
                    ActiveRuleSpec(
                        rule_id=rule.id,
                        rule_version_id=rv.id,
                        code=rule.code,
                        name=rule.name,
                        version=1,
                        priority=rv.priority,
                        weight=rv.weight,
                        conditions=rv.conditions_json,
                        is_mandatory_override=rv.is_mandatory_override,
                        override_recommendation=rv.override_recommendation,
                    )
                )
            org_rules_specs[org.id] = specs

            pol = RiskPolicyModel(
                id=generate_uuid7(),
                organization_id=org.id,
                name="Default Hybrid Policy",
                description="Balanced 60% XGBoost ML / 25% Fraud Rules / 15% Isolation Forest policy",
                status="ACTIVE",
                created_by=risk_user.id,
            )
            session.add(pol)
            await session.flush()
            pv = RiskPolicyVersionModel(
                id=generate_uuid7(),
                organization_id=org.id,
                policy_id=pol.id,
                version=1,
                thresholds_json={"low_max": 29.99, "medium_max": 59.99, "high_max": 79.99},
                weights_json={"ml": 0.60, "rules": 0.25, "anomaly": 0.15},
                fallback_mode="RULES_ONLY_REVIEW",
                status="ACTIVE",
                created_by=risk_user.id,
                approved_by=admin_user.id,
                activated_at=now,
            )
            session.add(pv)
            await session.flush()
            pol.active_version_id = pv.id
            org_policy_versions[org.id] = pv

            # Paystack Test Mode integration
            integ = OrganizationIntegrationModel(
                id=generate_uuid7(),
                organization_id=org.id,
                provider_id=paystack_provider.id,
                provider_code="PAYSTACK_TEST",
                environment="SANDBOX_TEST",
                display_name=f"{org.name} Paystack Test Mode",
                webhook_secret_ref="env:PAYSTACK_WEBHOOK_SECRET",
                api_key_ref="env:PAYSTACK_SECRET_KEY",
                config_json={"verify_with_provider_api": False},
                status="ACTIVE",
                created_by=admin_user.id,
            )
            session.add(integ)
            paystack_integrations_summary[org.slug] = str(integ.id)

            # Machine-to-Machine API Client
            prefix = f"fg_{org.slug[:6].replace('-', '')}"
            raw_secret = secrets.token_urlsafe(24)
            session.add(
                ApiClientModel(
                    id=generate_uuid7(),
                    organization_id=org.id,
                    name=f"{org.name} Core Ingestion Client",
                    client_key_prefix=prefix,
                    credential_reference=f"sandbox/{prefix}",
                    secret_hash=hash_secret(raw_secret),
                    scopes_json=["transactions:ingest", "transactions:read"],
                    status="ACTIVE",
                    created_by=admin_user.id,
                )
            )
            api_tokens_summary[org.slug] = f"{prefix}.{raw_secret}"

        # 4. Register Trained ML Artifacts & Metrics
        active_mv, manifest = await _register_trained_ml_artifacts(
            session,
            primary_org_id=orgs[0].id,
            ml_user_id=ml_user.id,
            risk_user_id=risk_user.id,
        )

        # 5. Generate & Score Realistic Synthetic Transactions Across the 3 Organizations
        bundle = generate_synthetic_fraud_dataset(
            n_transactions=total_txns,
            n_customers=total_customers,
            fraud_rate=0.015,
            seed=seed,
            start_date=now - timedelta(days=88),
        )
        df = bundle.dataframe
        engine = get_inference_engine()
        probs_batch: np.ndarray | None = None
        anom_batch: np.ndarray | None = None

        if engine.is_ready() and engine._classifier is not None:
            X_all = df[list(CORE_FEATURE_NAMES)]
            probs_batch = engine._classifier.predict_proba(X_all)[:, 1]
            if engine._iso_bundle is not None:
                pipe = engine._iso_bundle["pipeline"]
                raw_anom = -pipe.named_steps["detector"].decision_function(
                    pipe.named_steps["scaler"].transform(X_all)
                )
                s_min = float(engine._iso_bundle["score_min"])
                s_max = float(engine._iso_bundle["score_max"])
                anom_batch = np.clip((raw_anom - s_min) / max(1e-6, s_max - s_min), 0.0, 1.0) * 100.0

        # Partition customers across the 3 orgs (60% org0, 25% org1, 15% org2)
        unique_custs = df["customer_reference"].unique().tolist()
        cust_org_map: dict[str, OrganizationModel] = {}
        cust_id_map: dict[tuple[uuid.UUID, str], uuid.UUID] = {}
        cust_stats: dict[uuid.UUID, dict[str, Any]] = {}

        for i, c_ref in enumerate(unique_custs):
            if i % 20 < 12:
                org = orgs[0]
            elif i % 20 < 17:
                org = orgs[1]
            else:
                org = orgs[2]
            cust_org_map[c_ref] = org
            cid = generate_uuid7()
            cust_id_map[(org.id, c_ref)] = cid
            cust_stats[cid] = {
                "org_id": org.id,
                "sum_amt": 0,
                "max_amt": 0,
                "count": 0,
                "last_ts": None,
                "last_channel": None,
                "last_country": "NG",
                "high_risk": False,
            }
            session.add(
                CustomerModel(
                    id=cid,
                    organization_id=org.id,
                    external_reference=c_ref,
                    display_name=f"Customer {c_ref}",
                    account_opened_at=now - timedelta(days=180 + (i % 700)),
                    country="NG" if org.default_currency == "NGN" else "US",
                    risk_level="LOW",
                    status="ACTIVE",
                )
            )
        await session.flush()

        policy_cfg = RiskPolicyConfig()
        flagged_alerts_for_cases: list[tuple[uuid.UUID, FraudAlertModel, int]] = []
        seen_devices: set[tuple[uuid.UUID, str]] = set()
        seen_bens: set[tuple[uuid.UUID, str]] = set()
        total_alerts = 0

        batch_l1: list[Any] = []
        batch_l2: list[Any] = []
        batch_l3: list[Any] = []

        async def _flush_batches() -> None:
            if batch_l1:
                session.add_all(batch_l1)
                await session.flush()
                batch_l1.clear()
            if batch_l2:
                session.add_all(batch_l2)
                await session.flush()
                batch_l2.clear()
            if batch_l3:
                session.add_all(batch_l3)
                await session.flush()
                batch_l3.clear()

        for idx, row in enumerate(df.itertuples(index=False)):
            org = cust_org_map[row.customer_reference]
            cid = cust_id_map[(org.id, row.customer_reference)]
            txn_id = generate_uuid7()
            ts = row.occurred_at.to_pydatetime()
            amt = int(row.amount_minor)
            currency = org.default_currency if idx % 5 != 0 else row.currency

            batch_l1.append(
                TransactionModel(
                    id=txn_id,
                    organization_id=org.id,
                    customer_id=cid,
                    provider_code="INTERNAL_SIMULATOR",
                    external_reference=row.external_reference,
                    amount_minor=amt,
                    currency=currency,
                    transaction_type=row.transaction_type,
                    status="SCORED",
                    occurred_at=ts,
                    ingested_at=ts,
                )
            )

            dev_id: uuid.UUID | None = None
            if (cid, row.device_reference) not in seen_devices and len(seen_devices) < total_customers * 2:
                seen_devices.add((cid, row.device_reference))
                dev_id = generate_uuid7()
                batch_l1.append(
                    CustomerDeviceModel(
                        id=dev_id,
                        organization_id=org.id,
                        customer_id=cid,
                        fingerprint_hash=sha256_hex(f"{org.id}:{row.device_reference}"),
                        device_label=str(row.device_reference)[:128],
                        is_trusted=bool(row.device_seen_before >= 1.0),
                        first_seen_at=ts,
                        last_seen_at=ts,
                    )
                )

            ben_id: uuid.UUID | None = None
            if (cid, row.beneficiary_reference) not in seen_bens and len(seen_bens) < total_customers * 2:
                seen_bens.add((cid, row.beneficiary_reference))
                ben_id = generate_uuid7()
                batch_l1.append(
                    BeneficiaryModel(
                        id=ben_id,
                        organization_id=org.id,
                        customer_id=cid,
                        beneficiary_reference_hash=sha256_hex(f"{org.id}:{row.beneficiary_reference}"),
                        beneficiary_alias=str(row.beneficiary_reference)[:128],
                        country=row.country,
                        first_seen_at=ts,
                        last_seen_at=ts,
                    )
                )

            batch_l2.append(
                TransactionMetadataModel(
                    transaction_id=txn_id,
                    organization_id=org.id,
                    channel=row.channel,
                    country=row.country,
                    device_id=dev_id,
                    device_reference=row.device_reference,
                    beneficiary_id=ben_id,
                    beneficiary_reference=row.beneficiary_reference,
                    extra_json={"seeded_profile": profile},
                )
            )

            feat_dict = {col: float(getattr(row, col)) for col in CORE_FEATURE_NAMES}
            batch_l2.append(
                TransactionFeatureModel(
                    transaction_id=txn_id,
                    organization_id=org.id,
                    feature_version=FEATURE_VERSION,
                    features_json=feat_dict,
                    missing_feature_count=0,
                    computed_at=ts,
                )
            )

            rule_ctx = {
                **feat_dict,
                "device_seen_before": int(row.device_seen_before),
                "beneficiary_seen_before": int(row.beneficiary_seen_before),
                "currency": currency,
                "channel": row.channel,
                "country": row.country,
                "transaction_type": row.transaction_type,
                "hour_of_day": int(ts.hour),
                "rapid_channel_change": int(row.rapid_channel_change),
                "location_anomaly": int(row.location_anomaly),
            }
            r_eval = evaluate_rules(org_rules_specs[org.id], rule_ctx)
            prob = float(probs_batch[idx]) if probs_batch is not None else 0.05
            anom = float(anom_batch[idx]) if anom_batch is not None else 12.0

            hybrid = compute_hybrid_risk(
                fraud_probability=prob,
                rules_score=r_eval.rules_score,
                anomaly_score=anom,
                matched_rule_codes=r_eval.matched_reason_codes,
                mandatory_override=r_eval.mandatory_override,
                override_recommendation=r_eval.override_recommendation,
                policy=policy_cfg,
                ml_available=probs_batch is not None,
            )

            ra_id = generate_uuid7()
            batch_l2.append(
                RiskAssessmentModel(
                    id=ra_id,
                    organization_id=org.id,
                    transaction_id=txn_id,
                    model_version_id=active_mv.id if active_mv else None,
                    policy_version_id=org_policy_versions[org.id].id,
                    feature_version=FEATURE_VERSION,
                    risk_score=hybrid.risk_score,
                    risk_level=hybrid.risk_level.value,
                    fraud_probability=Decimal(str(round(prob, 8))),
                    ml_score=hybrid.normalized_ml_score,
                    rules_score=hybrid.rules_score,
                    anomaly_score=hybrid.normalized_anomaly_score,
                    scoring_mode=hybrid.scoring_mode,
                    scoring_latency_ms=Decimal("18.40"),
                    scored_at=ts,
                )
            )
            batch_l3.append(
                RiskDecisionModel(
                    id=generate_uuid7(),
                    organization_id=org.id,
                    assessment_id=ra_id,
                    recommendation=hybrid.recommendation.value,
                    reason_codes=hybrid.reason_codes,
                    override_applied=hybrid.override_applied,
                    is_advisory=True,
                    decided_at=ts,
                )
            )

            if active_mv and (idx < 300 or hybrid.risk_level.value in {"HIGH", "CRITICAL"}):
                batch_l3.append(
                    MLPredictionModel(
                        id=generate_uuid7(),
                        organization_id=org.id,
                        transaction_id=txn_id,
                        assessment_id=ra_id,
                        model_version_id=active_mv.id,
                        probability=Decimal(str(round(prob, 8))),
                        anomaly_score=Decimal(str(round(anom, 2))),
                        inference_latency_ms=Decimal("14.20"),
                        shap_values_json={},
                        predicted_at=ts,
                    )
                )

            if hybrid.risk_level.value in {"HIGH", "CRITICAL"}:
                for ev in r_eval.evaluations:
                    if ev.matched:
                        batch_l3.append(
                            RuleEvaluationModel(
                                id=generate_uuid7(),
                                organization_id=org.id,
                                transaction_id=txn_id,
                                assessment_id=ra_id,
                                rule_version_id=ev.rule_version_id,
                                matched=True,
                                contribution=ev.contribution,
                                reason_code=ev.rule_code,
                                evaluation_details_json={"rule_name": ev.rule_name},
                                evaluated_at=ts,
                            )
                        )
                        batch_l3.append(
                            RiskFactorModel(
                                id=generate_uuid7(),
                                organization_id=org.id,
                                assessment_id=ra_id,
                                factor_code=ev.rule_code,
                                source_type="RULE",
                                contribution=ev.contribution,
                                direction="INCREASES_RISK",
                                description=ev.rule_name,
                            )
                        )

                alert = FraudAlertModel(
                    id=generate_uuid7(),
                    organization_id=org.id,
                    transaction_id=txn_id,
                    assessment_id=ra_id,
                    dedup_key=f"txn:{txn_id}:{hybrid.risk_level.value}",
                    severity=hybrid.risk_level.value,
                    status="OPEN",
                    title=f"{hybrid.risk_level.value} alert on {row.external_reference}",
                    summary=f"Score={hybrid.risk_score} | Rec={hybrid.recommendation.value} | Drivers={', '.join(hybrid.reason_codes[:4])}",
                    created_at=ts,
                )
                batch_l3.append(alert)
                total_alerts += 1
                flagged_alerts_for_cases.append((org.id, alert, int(row.is_fraud)))

            st = cust_stats[cid]
            st["sum_amt"] += amt
            st["max_amt"] = max(st["max_amt"], amt)
            st["count"] += 1
            st["last_ts"] = ts
            st["last_channel"] = row.channel
            st["last_country"] = row.country
            if hybrid.risk_level.value in {"HIGH", "CRITICAL"}:
                st["high_risk"] = True

            if (idx + 1) % 500 == 0:
                await _flush_batches()

        await _flush_batches()

        # Persist customer profiles
        for cid, st in cust_stats.items():
            cnt = st["count"]
            session.add(
                CustomerProfileModel(
                    customer_id=cid,
                    organization_id=st["org_id"],
                    average_amount=int(st["sum_amt"] / max(1, cnt)),
                    max_amount=st["max_amt"],
                    transaction_count=cnt,
                    failed_transaction_count=0,
                    historical_anomaly_score=Decimal("52.00" if st["high_risk"] else "12.00"),
                    last_transaction_at=st["last_ts"],
                    last_channel=st["last_channel"],
                    last_country=st["last_country"],
                )
            )
        await session.flush()

        # 6. Create Investigation Cases across statuses + verified fraud labels
        statuses_cycle = ["OPEN", "ASSIGNED", "INVESTIGATING", "PENDING_REVIEW", "CONFIRMED", "DISMISSED", "ESCALATED"]
        created_cases = 0
        for c_idx, (org_id, alert, true_fraud) in enumerate(flagged_alerts_for_cases[:target_cases]):
            st_name = statuses_cycle[c_idx % len(statuses_cycle)]
            if st_name in {"CONFIRMED", "DISMISSED"}:
                st_name = "CONFIRMED" if true_fraud == 1 else "DISMISSED"
            case_id = generate_uuid7()
            case = InvestigationCaseModel(
                id=case_id,
                organization_id=org_id,
                case_number=f"CASE-202611-{c_idx + 1:04d}",
                title=f"Investigation: {alert.title}",
                description=alert.summary,
                assigned_to=analyst_user.id if st_name != "OPEN" else None,
                priority="CRITICAL" if alert.severity == "CRITICAL" else "HIGH",
                status=st_name,
                resolution_outcome=st_name if st_name in {"CONFIRMED", "DISMISSED"} else None,
                resolution_notes="Verified during sandbox seed review" if st_name in {"CONFIRMED", "DISMISSED"} else None,
                resolved_by=analyst_user.id if st_name in {"CONFIRMED", "DISMISSED", "PENDING_REVIEW"} else None,
                approved_by=compliance_user.id if st_name in {"CONFIRMED", "DISMISSED"} else None,
                resolved_at=now if st_name in {"CONFIRMED", "DISMISSED"} else None,
                created_by=risk_user.id,
            )
            session.add(case)
            await session.flush()
            session.add(CaseAlertModel(case_id=case.id, alert_id=alert.id, organization_id=org_id))
            session.add(
                CaseStatusHistoryModel(
                    id=generate_uuid7(),
                    organization_id=org_id,
                    case_id=case.id,
                    previous_status=None,
                    new_status=st_name,
                    notes="Seeded sandbox investigation case",
                    changed_by=risk_user.id,
                )
            )
            session.add(
                CaseCommentModel(
                    id=generate_uuid7(),
                    organization_id=org_id,
                    case_id=case.id,
                    author_id=analyst_user.id,
                    comment="Initial triage completed: reviewing device familiarity, velocity spike, and SHAP attribution.",
                )
            )
            if st_name in {"CONFIRMED", "DISMISSED"}:
                alert.status = "RESOLVED"
                session.add(
                    FraudLabelModel(
                        id=generate_uuid7(),
                        organization_id=org_id,
                        transaction_id=alert.transaction_id,
                        case_id=case.id,
                        label="FRAUD" if st_name == "CONFIRMED" else "LEGITIMATE",
                        source="INVESTIGATION",
                        verification_status="VERIFIED",
                        submitted_by=analyst_user.id,
                        verified_by=compliance_user.id,
                        verified_at=now,
                    )
                )
            created_cases += 1

        # 7. Create baseline drift reports over last 7 days for Model Monitoring charts
        if active_mv and manifest and manifest.get("reference_stats_path"):
            ref_path = Path(manifest["reference_stats_path"])
            if await asyncio.to_thread(ref_path.exists):
                for day_offset in range(6, -1, -1):
                    sample_df = df[list(CORE_FEATURE_NAMES)].sample(n=min(400, len(df)), random_state=seed + day_offset)
                    drift = compute_drift_report(
                        reference_stats_path=ref_path,
                        current_features_df=sample_df,
                        current_probabilities=(
                            probs_batch[:400].tolist() if probs_batch is not None else [0.02] * 400
                        ),
                    )
                    session.add(
                        MLDriftReportModel(
                            id=generate_uuid7(),
                            organization_id=orgs[0].id,
                            model_version_id=active_mv.id,
                            drift_score=Decimal(str(drift["drift_score"])),
                            psi_score=Decimal(str(drift["psi_score"])),
                            ks_statistic=Decimal(str(drift["ks_statistic"])),
                            missing_feature_ratio=Decimal(str(drift["missing_feature_ratio"])),
                            prediction_mean=Decimal(str(drift["prediction_mean"])),
                            alert_triggered=drift["alert_triggered"],
                            feature_drift_json=drift["feature_drift"],
                            report_date=date.today() - timedelta(days=day_offset),
                        )
                    )

        for org in orgs:
            await record_audit_event(
                session,
                organization_id=org.id,
                actor_id=admin_user.id,
                action="SANDBOX_ENVIRONMENT_SEEDED",
                resource_type="organization",
                resource_id=str(org.id),
                details={"profile": profile, "seed": seed},
            )

        await session.commit()

    # Persist local sandbox credentials strictly in gitignored local_storage/
    creds_path = Path(settings.LOCAL_STORAGE_PATH) / "sandbox_demo_credentials.json"
    creds_path.parent.mkdir(parents=True, exist_ok=True)
    summary = {
        "status": "SEEDED",
        "profile": profile,
        "organizations": [{"id": str(o.id), "name": o.name, "slug": o.slug} for o in orgs],
        "users_count": len(DEMO_USERS_SPEC),
        "customers_count": len(unique_custs),
        "transactions_count": total_txns,
        "alerts_count": total_alerts,
        "cases_count": created_cases,
        "demo_password_generated": demo_password,
        "demo_accounts": [
            {"email": e, "role": r} for e, _, r, _ in DEMO_USERS_SPEC[:7]
        ],
        "api_client_tokens": api_tokens_summary,
        "paystack_integrations": paystack_integrations_summary,
    }
    creds_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed FinGuard AI sandbox environment.")
    parser.add_argument("--profile", choices=["light", "full"], default="light")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    res = asyncio.run(seed_sandbox(profile=args.profile, seed=args.seed))
    asyncio.run(dispose_engine())
    print(
        json.dumps(
            {k: v for k, v in res.items() if k not in {"demo_password_generated", "api_client_tokens"}},
            indent=2,
        )
    )
    print("Local demo credentials saved to local_storage/sandbox_demo_credentials.json (gitignored).")


if __name__ == "__main__":
    main()
