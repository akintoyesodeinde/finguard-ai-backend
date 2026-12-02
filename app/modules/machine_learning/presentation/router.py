"""ML model registry, training jobs, metrics, maker-checker promotion/rollback & drift API."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_permission
from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.exceptions import ConflictError, MakerCheckerViolationError, NotFoundError
from app.core.telemetry import MODEL_FEATURE_DRIFT_SCORE
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.messaging.events import DomainEventType
from app.infrastructure.messaging.outbox import enqueue_outbox_event
from app.infrastructure.persistence.redis_cache import get_redis_cache
from app.modules.audit.application.service import record_audit_event
from app.modules.identity.domain.rbac import (
    AuthenticatedPrincipal,
    PermissionCode,
    check_maker_checker_distinct,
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
from app.modules.transactions.infrastructure.models import TransactionFeatureModel
from ml.inference.engine import get_inference_engine
from ml.monitoring.drift import compute_drift_report
from ml.training.train_pipeline import run_full_training_benchmark

router = APIRouter(tags=["Machine Learning & MLOps"])


class StartTrainingRunRequest(BaseModel):
    dataset_name: str = Field(default="finguard-synthetic-v1")
    algorithm: str = Field(default="XGBOOST", pattern=r"^(LOGISTIC_REGRESSION|RANDOM_FOREST|XGBOOST|ALL)$")
    n_transactions: int = Field(default=6000, ge=500, le=100000)
    fraud_rate: float = Field(default=0.015, ge=0.005, le=0.20)
    seed: int = Field(default=42, ge=1, le=999999)
    version_tag: str = Field(default="1.1.0", max_length=32)


class PromoteModelRequest(BaseModel):
    environment: str = Field(default="SANDBOX")
    notes: str | None = None


@router.get("/ml/datasets")
async def list_datasets(
    _principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ML_VIEW_METRICS)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(select(MLDatasetModel).order_by(desc(MLDatasetModel.created_at)))
    ).scalars().all()
    return {
        "items": [
            {
                "id": str(d.id),
                "name": d.name,
                "source_type": d.source_type,
                "version": d.version,
                "checksum": d.checksum,
                "row_count": d.row_count,
                "fraud_rate": float(d.fraud_rate),
                "seed": d.seed,
                "schema_version": d.schema_version,
                "created_at": d.created_at.isoformat(),
            }
            for d in rows
        ]
    }


@router.get("/ml/models")
async def list_models(
    _principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ML_VIEW_METRICS)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    models = (await session.execute(select(MLModelModel).order_by(MLModelModel.name.asc()))).scalars().all()
    items = []
    for m in models:
        versions = (
            await session.execute(
                select(MLModelVersionModel)
                .where(MLModelVersionModel.model_id == m.id)
                .order_by(desc(MLModelVersionModel.created_at))
            )
        ).scalars().all()
        ver_list = []
        for v in versions:
            metrics_rows = (
                await session.execute(
                    select(MLModelMetricModel).where(MLModelMetricModel.model_version_id == v.id)
                )
            ).scalars().all()
            ver_list.append(
                {
                    "id": str(v.id),
                    "version": v.version,
                    "status": v.status,
                    "artifact_uri": v.artifact_uri,
                    "artifact_checksum": v.artifact_checksum,
                    "feature_version": v.feature_version,
                    "proposed_by": str(v.proposed_by) if v.proposed_by else None,
                    "approved_by": str(v.approved_by) if v.approved_by else None,
                    "promoted_at": v.promoted_at.isoformat() if v.promoted_at else None,
                    "created_at": v.created_at.isoformat(),
                    "metrics": {mr.metric_name: float(mr.metric_value) for mr in metrics_rows},
                }
            )
        items.append(
            {
                "id": str(m.id),
                "name": m.name,
                "model_type": m.model_type,
                "description": m.description,
                "versions": ver_list,
            }
        )
    return {
        "items": items,
        "loaded_inference_version": get_inference_engine().active_version,
    }


@router.get("/ml/training-runs")
async def list_training_runs(
    _principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ML_VIEW_METRICS)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    runs = (
        await session.execute(
            select(MLTrainingRunModel).order_by(desc(MLTrainingRunModel.created_at)).limit(50)
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": str(r.id),
                "dataset_id": str(r.dataset_id),
                "algorithm": r.algorithm,
                "mlflow_run_id": r.mlflow_run_id,
                "status": r.status,
                "hyperparameters": r.hyperparameters_json,
                "started_at": r.started_at.isoformat(),
                "completed_at": r.completed_at.isoformat() if r.completed_at else None,
                "error_message": r.error_message,
            }
            for r in runs
        ]
    }


@router.post("/ml/training-runs", status_code=status.HTTP_201_CREATED)
async def create_training_run(
    body: StartTrainingRunRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.ML_TRAIN, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Execute real ML model training off the event loop and persist lineage, metrics & candidate versions."""
    settings = get_settings()
    if settings.DISABLE_RUNTIME_ML_TRAINING:
        raise ConflictError(
            "Online ML training is disabled in the lightweight 1 GiB AWS sandbox profile "
            "to protect real-time fraud scoring memory. Run scripts/train_models.py locally "
            "or via GitHub Actions CI and deploy verified SHA-256 model artifacts."
        )
    artifacts_dir = Path(settings.ML_ARTIFACTS_DIR)

    # Offload CPU-bound training strictly to worker thread (never block FastAPI event loop!)
    train_results = await asyncio.to_thread(
        run_full_training_benchmark,
        artifacts_dir=artifacts_dir,
        n_transactions=body.n_transactions,
        n_customers=max(200, body.n_transactions // 15),
        fraud_rate=body.fraud_rate,
        seed=body.seed,
        version_tag=body.version_tag,
    )

    ds_meta = train_results["dataset"]
    dataset = MLDatasetModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        name=body.dataset_name,
        source_type="SYNTHETIC",
        version=f"v{body.version_tag}-seed{body.seed}",
        object_key=f"datasets/{body.dataset_name}_v{body.version_tag}.csv",
        checksum=ds_meta["checksum"],
        row_count=ds_meta["row_count"],
        fraud_rate=Decimal(str(ds_meta["fraud_rate"])),
        seed=body.seed,
        schema_version=ds_meta["feature_version"],
        metadata_json=train_results["split_sizes"],
    )
    session.add(dataset)
    await session.flush()

    now = datetime.now(UTC).replace(tzinfo=None)
    run = MLTrainingRunModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        dataset_id=dataset.id,
        algorithm=body.algorithm,
        mlflow_run_id=train_results["models"]["xgboost"]["mlflow_run_id"],
        hyperparameters_json={
            "n_transactions": body.n_transactions,
            "fraud_rate": body.fraud_rate,
            "seed": body.seed,
        },
        status="COMPLETED",
        started_by=principal.actor_id,
        started_at=now,
        completed_at=now,
    )
    session.add(run)
    await session.flush()

    registered_versions: list[dict[str, Any]] = []
    for _key, m_info in train_results["models"].items():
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
                description=f"FinGuard AI {m_info['algorithm']} fraud model",
            )
            session.add(model)
            await session.flush()

        ver_str = f"{m_info['version']}-{str(run.id)[:6]}"
        mv = MLModelVersionModel(
            id=generate_uuid7(),
            organization_id=principal.organization_id,
            model_id=model.id,
            training_run_id=run.id,
            version=ver_str,
            artifact_uri=m_info["artifact_path"],
            artifact_checksum=m_info["artifact_checksum"],
            feature_version=train_results["feature_version"],
            mlflow_model_uri=f"runs:/{m_info['mlflow_run_id']}/model",
            status="CANDIDATE",
            proposed_by=principal.actor_id,
        )
        session.add(mv)
        await session.flush()

        for metric_k, metric_v in m_info["metrics"].items():
            if isinstance(metric_v, (int, float)) and not isinstance(metric_v, bool):
                session.add(
                    MLModelMetricModel(
                        id=generate_uuid7(),
                        model_version_id=mv.id,
                        dataset_split="test",
                        metric_name=metric_k,
                        metric_value=Decimal(str(round(float(metric_v), 6))),
                    )
                )
        registered_versions.append(
            {"model_version_id": str(mv.id), "model_name": model.name, "version": ver_str, "status": mv.status}
        )

    await enqueue_outbox_event(
        session,
        organization_id=principal.organization_id,
        aggregate_type="ml_training_run",
        aggregate_id=run.id,
        event_type=DomainEventType.MODEL_TRAINING_COMPLETED,
        payload={"training_run_id": str(run.id), "versions": registered_versions},
    )
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="ML_TRAINING_COMPLETED",
        resource_type="ml_training_run",
        resource_id=str(run.id),
        details={"algorithm": body.algorithm, "version_tag": body.version_tag},
    )
    await session.commit()
    return {
        "training_run_id": str(run.id),
        "status": run.status,
        "dataset": ds_meta,
        "registered_versions": registered_versions,
        "evaluation": {k: v["metrics"] for k, v in train_results["models"].items()},
    }


@router.get("/ml/training-runs/{run_id}")
async def get_training_run(
    run_id: uuid.UUID,
    _principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ML_VIEW_METRICS)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    run = await session.get(MLTrainingRunModel, run_id)
    if run is None:
        raise NotFoundError("Training run not found.")
    return {
        "id": str(run.id),
        "dataset_id": str(run.dataset_id),
        "algorithm": run.algorithm,
        "mlflow_run_id": run.mlflow_run_id,
        "status": run.status,
        "hyperparameters": run.hyperparameters_json,
        "started_at": run.started_at.isoformat(),
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "error_message": run.error_message,
    }


@router.get("/ml/models/{model_id}/metrics")
async def get_model_metrics(
    model_id: uuid.UUID,
    _principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ML_VIEW_METRICS)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    model = await session.get(MLModelModel, model_id)
    if model is None:
        raise NotFoundError("ML model not found.")

    versions = (
        await session.execute(
            select(MLModelVersionModel)
            .where(MLModelVersionModel.model_id == model.id)
            .order_by(desc(MLModelVersionModel.created_at))
        )
    ).scalars().all()

    manifest = get_inference_engine().get_manifest() or {}
    manifest_models = manifest.get("models", {})
    global_importance = {}
    confusion_matrix = None
    for m_val in manifest_models.values():
        if m_val.get("model_name") == model.name:
            global_importance = m_val.get("global_feature_importance", {})
            confusion_matrix = m_val.get("metrics", {}).get("confusion_matrix")

    result_versions = []
    for v in versions:
        m_rows = (
            await session.execute(
                select(MLModelMetricModel).where(MLModelMetricModel.model_version_id == v.id)
            )
        ).scalars().all()
        result_versions.append(
            {
                "model_version_id": str(v.id),
                "version": v.version,
                "status": v.status,
                "metrics": {mr.metric_name: float(mr.metric_value) for mr in m_rows},
            }
        )

    return {
        "model_id": str(model.id),
        "model_name": model.name,
        "model_type": model.model_type,
        "versions": result_versions,
        "global_feature_importance": global_importance,
        "confusion_matrix": confusion_matrix,
    }


@router.post("/ml/model-versions/{version_id}/promote")
async def promote_model_version(
    version_id: uuid.UUID,
    body: PromoteModelRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.ML_APPROVE_PROMOTION, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Promote candidate ML model version with strict maker-checker approval (Section 15.4)."""
    mv = await session.get(MLModelVersionModel, version_id)
    if mv is None:
        raise NotFoundError("Model version not found.")

    if not check_maker_checker_distinct(mv.proposed_by, principal.actor_id):
        raise MakerCheckerViolationError(
            "Maker-checker violation: the ML Engineer who proposed/trained a model version cannot approve its promotion."
        )

    prior_active = (
        await session.execute(
            select(MLModelVersionModel).where(
                MLModelVersionModel.status == "ACTIVE",
                MLModelVersionModel.id != mv.id,
            )
        )
    ).scalars().all()
    for p in prior_active:
        p.status = "RETIRED"

    now = datetime.now(UTC).replace(tzinfo=None)
    mv.status = "ACTIVE"
    mv.approved_by = principal.actor_id
    mv.promoted_at = now

    dep = MLModelDeploymentModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        model_version_id=mv.id,
        environment=body.environment,
        deployment_status="ACTIVE",
        deployed_by=principal.actor_id,
        approved_by=principal.actor_id,
        deployed_at=now,
    )
    session.add(dep)

    await enqueue_outbox_event(
        session,
        organization_id=principal.organization_id,
        aggregate_type="ml_model_version",
        aggregate_id=mv.id,
        event_type=DomainEventType.MODEL_PROMOTION_APPROVED,
        payload={"model_version_id": str(mv.id), "version": mv.version, "environment": body.environment},
    )
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="ML_MODEL_PROMOTED",
        resource_type="ml_model_version",
        resource_id=str(mv.id),
        details={"version": mv.version, "environment": body.environment},
    )
    await session.commit()
    await get_redis_cache().invalidate_category(principal.organization_id, "model_metadata")
    get_inference_engine().load_from_manifest()
    return {
        "model_version_id": str(mv.id),
        "version": mv.version,
        "status": mv.status,
        "approved_by": str(principal.actor_id),
        "promoted_at": now.isoformat(),
    }


@router.post("/ml/model-versions/{version_id}/rollback")
async def rollback_model_version(
    version_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.ML_APPROVE_PROMOTION, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    target = await session.get(MLModelVersionModel, version_id)
    if target is None:
        raise NotFoundError("Target rollback model version not found.")

    active_rows = (
        await session.execute(
            select(MLModelVersionModel).where(MLModelVersionModel.status == "ACTIVE")
        )
    ).scalars().all()
    for row in active_rows:
        row.status = "ROLLED_BACK"

    now = datetime.now(UTC).replace(tzinfo=None)
    target.status = "ACTIVE"
    target.promoted_at = now

    session.add(
        MLModelDeploymentModel(
            id=generate_uuid7(),
            organization_id=principal.organization_id,
            model_version_id=target.id,
            environment="SANDBOX",
            deployment_status="ROLLED_BACK_ACTIVE",
            deployed_by=principal.actor_id,
            approved_by=principal.actor_id,
            deployed_at=now,
        )
    )
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="ML_MODEL_ROLLED_BACK",
        resource_type="ml_model_version",
        resource_id=str(target.id),
        details={"restored_version": target.version},
    )
    await session.commit()
    return {"restored_model_version_id": str(target.id), "version": target.version, "status": "ACTIVE"}


@router.get("/ml/drift-reports")
async def list_drift_reports(
    _principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ML_VIEW_METRICS)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(MLDriftReportModel, MLModelVersionModel.version)
            .join(MLModelVersionModel, MLModelVersionModel.id == MLDriftReportModel.model_version_id)
            .order_by(desc(MLDriftReportModel.report_date), desc(MLDriftReportModel.created_at))
            .limit(60)
        )
    ).all()
    return {
        "items": [
            {
                "id": str(r.id),
                "model_version_id": str(r.model_version_id),
                "model_version": mv_ver,
                "drift_score": float(r.drift_score),
                "psi_score": float(r.psi_score),
                "ks_statistic": float(r.ks_statistic),
                "missing_feature_ratio": float(r.missing_feature_ratio),
                "prediction_mean": float(r.prediction_mean),
                "alert_triggered": r.alert_triggered,
                "feature_drift": r.feature_drift_json,
                "report_date": r.report_date.isoformat(),
            }
            for r, mv_ver in rows
        ]
    }


@router.post("/ml/drift-reports/run", status_code=status.HTTP_201_CREATED)
async def trigger_drift_check(
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.ML_VIEW_METRICS, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    mv = (
        await session.execute(
            select(MLModelVersionModel)
            .where(MLModelVersionModel.status == "ACTIVE")
            .order_by(desc(MLModelVersionModel.promoted_at))
            .limit(1)
        )
    ).scalar_one_or_none()
    if mv is None:
        raise NotFoundError("No active ML model version available for drift computation.")

    ref_path = await asyncio.to_thread(get_inference_engine().resolve_reference_stats_path)
    if ref_path is None:
        raise NotFoundError("Reference baseline statistics file not found.")

    feat_rows = (
        await session.execute(
            select(TransactionFeatureModel)
            .where(TransactionFeatureModel.organization_id == principal.organization_id)
            .order_by(desc(TransactionFeatureModel.computed_at))
            .limit(500)
        )
    ).scalars().all()
    pred_rows = (
        await session.execute(
            select(MLPredictionModel.probability)
            .where(MLPredictionModel.organization_id == principal.organization_id)
            .order_by(desc(MLPredictionModel.predicted_at))
            .limit(500)
        )
    ).scalars().all()

    df = pd.DataFrame([f.features_json for f in feat_rows]) if feat_rows else pd.DataFrame()
    missing_ratio = (
        sum(f.missing_feature_count for f in feat_rows) / max(1, len(feat_rows) * 12)
        if feat_rows
        else 0.0
    )
    report_data = compute_drift_report(
        reference_stats_path=ref_path,
        current_features_df=df,
        current_probabilities=[float(p) for p in pred_rows],
        missing_feature_ratio=missing_ratio,
    )

    row = MLDriftReportModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        model_version_id=mv.id,
        drift_score=Decimal(str(report_data["drift_score"])),
        psi_score=Decimal(str(report_data["psi_score"])),
        ks_statistic=Decimal(str(report_data["ks_statistic"])),
        missing_feature_ratio=Decimal(str(report_data["missing_feature_ratio"])),
        prediction_mean=Decimal(str(report_data["prediction_mean"])),
        alert_triggered=report_data["alert_triggered"],
        feature_drift_json=report_data["feature_drift"],
        report_date=date.today(),
    )
    session.add(row)
    MODEL_FEATURE_DRIFT_SCORE.labels(model_version=mv.version).set(report_data["psi_score"])
    if report_data["alert_triggered"]:
        await enqueue_outbox_event(
            session,
            organization_id=principal.organization_id,
            aggregate_type="ml_drift_report",
            aggregate_id=row.id,
            event_type=DomainEventType.MODEL_DRIFT_DETECTED,
            payload={"model_version": mv.version, "psi_score": report_data["psi_score"]},
        )
    await session.commit()
    return {"id": str(row.id), "model_version": mv.version, **report_data}
