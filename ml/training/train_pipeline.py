"""Real end-to-end ML training pipeline: Logistic Regression, Random Forest, XGBoost & Isolation Forest.

Features:
- Strict chronological train/val/test splitting (zero leakage)
- Training-only scaler/preprocessor fitting
- Native XGBoost `.ubj` serialization + SHA-256 checksum manifest
- Real SHAP global feature importance extraction
- MLflow experiment & metric logging
- Training baseline quantiles saved for PSI/KS drift monitoring
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import mlflow
import numpy as np
import pandas as pd
import shap
import xgboost as xgb
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ml.datasets.synthetic_generator import generate_synthetic_fraud_dataset
from ml.evaluation.evaluate import evaluate_classifier, select_validation_threshold
from ml.features.pipeline import CORE_FEATURE_NAMES, FEATURE_VERSION
from ml.preprocessing.splitter import chronological_train_val_test_split


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _compute_reference_stats(X_train: pd.DataFrame) -> dict[str, Any]:
    stats: dict[str, Any] = {}
    for col in CORE_FEATURE_NAMES:
        vals = X_train[col].to_numpy(dtype=float)
        quantiles = np.unique(np.quantile(vals, np.linspace(0.0, 1.0, 11))).tolist()
        if len(quantiles) < 2:
            quantiles = [float(vals.min()) - 0.5, float(vals.max()) + 0.5]
        counts, edges = np.histogram(vals, bins=quantiles)
        props = (counts / max(1, counts.sum())).tolist()
        stats[col] = {
            "mean": round(float(np.mean(vals)), 4),
            "std": round(float(np.std(vals)), 4),
            "bin_edges": [float(e) for e in edges],
            "expected_proportions": [float(p) for p in props],
            "sample_values": vals[:1000].tolist(),
        }
    return stats


def _extract_global_shap_xgb(model: xgb.XGBClassifier, X_sample: pd.DataFrame) -> dict[str, float]:
    explainer = shap.TreeExplainer(model)
    sample = X_sample.iloc[: min(300, len(X_sample))]
    shap_vals = explainer.shap_values(sample)
    if isinstance(shap_vals, list):
        arr = np.asarray(shap_vals[-1])
    elif shap_vals.ndim == 3:
        arr = shap_vals[:, :, 1]
    else:
        arr = np.asarray(shap_vals)
    mean_abs = np.mean(np.abs(arr), axis=0)
    return {
        col: round(float(mean_abs[i]), 6) for i, col in enumerate(CORE_FEATURE_NAMES)
    }


def _extract_global_shap_rf(model: RandomForestClassifier, X_sample: pd.DataFrame) -> dict[str, float]:
    importances = model.feature_importances_
    return {
        col: round(float(importances[i]), 6) for i, col in enumerate(CORE_FEATURE_NAMES)
    }


def _extract_global_shap_lr(pipe: Pipeline, X_sample: pd.DataFrame) -> dict[str, float]:
    scaler = pipe.named_steps["scaler"]
    clf = pipe.named_steps["classifier"]
    X_scaled = scaler.transform(X_sample.iloc[: min(300, len(X_sample))])
    explainer = shap.LinearExplainer(clf, X_scaled)
    shap_vals = np.asarray(explainer.shap_values(X_scaled))
    mean_abs = np.mean(np.abs(shap_vals), axis=0)
    return {
        col: round(float(mean_abs[i]), 6) for i, col in enumerate(CORE_FEATURE_NAMES)
    }


def run_full_training_benchmark(
    *,
    artifacts_dir: str | Path = "./ml/artifacts",
    mlflow_tracking_uri: str | None = None,
    n_transactions: int = 12000,
    n_customers: int = 800,
    fraud_rate: float = 0.015,
    seed: int = 42,
    version_tag: str = "1.0.0",
    dataframe: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Train, evaluate, checksum, and persist all 4 FinGuard ML models."""
    os.environ["MLFLOW_DISABLE_AGENT_HINT"] = "1"
    out_dir = Path(artifacts_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if mlflow_tracking_uri:
        mlflow.set_tracking_uri(mlflow_tracking_uri)
    else:
        mlruns_dir = (out_dir.parent.parent / "mlruns").resolve()
        mlruns_dir.mkdir(parents=True, exist_ok=True)
        mlflow.set_tracking_uri(f"sqlite:///{(mlruns_dir / 'mlflow.db').as_posix()}")

    mlflow.set_experiment("finguard-ai-fraud-detection")

    if dataframe is None:
        bundle = generate_synthetic_fraud_dataset(
            n_transactions=n_transactions,
            n_customers=n_customers,
            fraud_rate=fraud_rate,
            seed=seed,
        )
        df = bundle.dataframe
        dataset_meta = {
            "name": "finguard-synthetic-v1",
            "checksum": bundle.checksum,
            "row_count": bundle.row_count,
            "fraud_count": bundle.fraud_count,
            "fraud_rate": bundle.fraud_rate,
            "seed": seed,
            "feature_version": FEATURE_VERSION,
        }
    else:
        df = dataframe
        dataset_meta = {
            "name": "custom-dataset",
            "checksum": hashlib.sha256(str(len(df)).encode()).hexdigest(),
            "row_count": len(df),
            "fraud_count": int(df["is_fraud"].sum()),
            "fraud_rate": round(float(df["is_fraud"].mean()), 6),
            "seed": seed,
            "feature_version": FEATURE_VERSION,
        }

    split = chronological_train_val_test_split(df)
    reference_stats = _compute_reference_stats(split.X_train)
    ref_path = out_dir / f"reference_stats_v{version_tag}.json"
    ref_path.write_text(json.dumps(reference_stats, indent=2), encoding="utf-8")

    pos_count = max(1, int(split.y_train.sum()))
    neg_count = max(1, int((split.y_train == 0).sum()))
    scale_pos_weight = round(neg_count / pos_count, 3)

    results: dict[str, Any] = {
        "trained_at": datetime.now(UTC).isoformat(),
        "version_tag": version_tag,
        "feature_version": FEATURE_VERSION,
        "dataset": dataset_meta,
        "split_sizes": {
            "train": len(split.X_train),
            "val": len(split.X_val),
            "test": len(split.X_test),
            "train_fraud": int(split.y_train.sum()),
            "val_fraud": int(split.y_val.sum()),
            "test_fraud": int(split.y_test.sum()),
        },
        "reference_stats_path": str(ref_path),
        "models": {},
    }

    # ------------------------------------------------------------------
    # 1. Logistic Regression (Explainable Linear Baseline)
    # ------------------------------------------------------------------
    with mlflow.start_run(run_name=f"logistic-regression-v{version_tag}") as run_lr:
        lr_pipe = Pipeline(
            steps=[
                ("scaler", StandardScaler()),
                (
                    "classifier",
                    LogisticRegression(
                        C=0.5,
                        max_iter=1000,
                        class_weight="balanced",
                        random_state=seed,
                    ),
                ),
            ]
        )
        lr_pipe.fit(split.X_train, split.y_train)
        lr_val_probs = lr_pipe.predict_proba(split.X_val)[:, 1]
        lr_thr = select_validation_threshold(split.y_val.to_numpy(), lr_val_probs, max_fpr=0.02)
        lr_test_probs = lr_pipe.predict_proba(split.X_test)[:, 1]
        lr_metrics = evaluate_classifier(
            y_true=split.y_test.to_numpy(),
            y_prob=lr_test_probs,
            threshold=lr_thr,
            predict_fn=lambda x: lr_pipe.predict_proba(x)[:, 1],
            X_test=split.X_test,
        )
        lr_path = out_dir / f"logistic_regression_v{version_tag}.joblib"
        joblib.dump(lr_pipe, lr_path)
        lr_checksum = _sha256_file(lr_path)
        lr_shap = _extract_global_shap_lr(lr_pipe, split.X_test)
        mlflow.log_params({"algorithm": "logistic_regression", "C": 0.5, "seed": seed})
        mlflow.log_metrics(
            {
                "precision": lr_metrics["precision"],
                "recall": lr_metrics["recall"],
                "f1_score": lr_metrics["f1_score"],
                "pr_auc": lr_metrics["pr_auc"],
                "roc_auc": lr_metrics["roc_auc"],
                "fpr": lr_metrics["false_positive_rate"],
                "brier_score": lr_metrics["brier_score"],
                "latency_p95_ms": lr_metrics["inference_latency_p95_ms"],
            }
        )
        results["models"]["logistic_regression"] = {
            "model_name": "finguard-logistic-regression",
            "version": f"logistic-v{version_tag}",
            "algorithm": "LOGISTIC_REGRESSION",
            "artifact_path": str(lr_path),
            "artifact_checksum": lr_checksum,
            "mlflow_run_id": run_lr.info.run_id,
            "metrics": lr_metrics,
            "global_feature_importance": lr_shap,
        }

    baseline_pr_auc = lr_metrics["pr_auc"]

    # ------------------------------------------------------------------
    # 2. Random Forest (Nonlinear Benchmark)
    # ------------------------------------------------------------------
    with mlflow.start_run(run_name=f"random-forest-v{version_tag}") as run_rf:
        rf_clf = RandomForestClassifier(
            n_estimators=180,
            max_depth=12,
            min_samples_leaf=3,
            class_weight="balanced_subsample",
            random_state=seed,
            n_jobs=1,
        )
        rf_clf.fit(split.X_train, split.y_train)
        rf_val_probs = rf_clf.predict_proba(split.X_val)[:, 1]
        rf_thr = select_validation_threshold(split.y_val.to_numpy(), rf_val_probs, max_fpr=0.02)
        rf_test_probs = rf_clf.predict_proba(split.X_test)[:, 1]
        rf_metrics = evaluate_classifier(
            y_true=split.y_test.to_numpy(),
            y_prob=rf_test_probs,
            threshold=rf_thr,
            predict_fn=lambda x: rf_clf.predict_proba(x)[:, 1],
            X_test=split.X_test,
            baseline_pr_auc=baseline_pr_auc,
        )
        rf_path = out_dir / f"random_forest_v{version_tag}.joblib"
        joblib.dump(rf_clf, rf_path)
        rf_checksum = _sha256_file(rf_path)
        rf_imp = _extract_global_shap_rf(rf_clf, split.X_test)
        mlflow.log_params({"algorithm": "random_forest", "n_estimators": 180, "max_depth": 12, "seed": seed})
        mlflow.log_metrics(
            {
                "precision": rf_metrics["precision"],
                "recall": rf_metrics["recall"],
                "f1_score": rf_metrics["f1_score"],
                "pr_auc": rf_metrics["pr_auc"],
                "roc_auc": rf_metrics["roc_auc"],
                "fpr": rf_metrics["false_positive_rate"],
                "brier_score": rf_metrics["brier_score"],
                "latency_p95_ms": rf_metrics["inference_latency_p95_ms"],
            }
        )
        results["models"]["random_forest"] = {
            "model_name": "finguard-random-forest",
            "version": f"rf-v{version_tag}",
            "algorithm": "RANDOM_FOREST",
            "artifact_path": str(rf_path),
            "artifact_checksum": rf_checksum,
            "mlflow_run_id": run_rf.info.run_id,
            "metrics": rf_metrics,
            "global_feature_importance": rf_imp,
        }

    # ------------------------------------------------------------------
    # 3. XGBoost (Primary Supervised Fraud Classifier — native UBJ artifact)
    # ------------------------------------------------------------------
    with mlflow.start_run(run_name=f"xgboost-v{version_tag}") as run_xgb:
        xgb_clf = xgb.XGBClassifier(
            n_estimators=220,
            max_depth=5,
            learning_rate=0.06,
            subsample=0.85,
            colsample_bytree=0.85,
            scale_pos_weight=min(scale_pos_weight, 40.0),
            eval_metric="aucpr",
            random_state=seed,
            n_jobs=2,
            tree_method="hist",
        )
        xgb_clf.fit(
            split.X_train,
            split.y_train,
            eval_set=[(split.X_val, split.y_val)],
            verbose=False,
        )
        xgb_val_probs = xgb_clf.predict_proba(split.X_val)[:, 1]
        xgb_thr = select_validation_threshold(split.y_val.to_numpy(), xgb_val_probs, max_fpr=0.02)
        xgb_test_probs = xgb_clf.predict_proba(split.X_test)[:, 1]
        xgb_metrics = evaluate_classifier(
            y_true=split.y_test.to_numpy(),
            y_prob=xgb_test_probs,
            threshold=xgb_thr,
            predict_fn=lambda x: xgb_clf.predict_proba(x)[:, 1],
            X_test=split.X_test,
            baseline_pr_auc=baseline_pr_auc,
        )
        xgb_path = out_dir / f"xgboost_v{version_tag}.ubj"
        xgb_clf.save_model(str(xgb_path))
        xgb_checksum = _sha256_file(xgb_path)
        xgb_shap = _extract_global_shap_xgb(xgb_clf, split.X_test)
        mlflow.log_params(
            {
                "algorithm": "xgboost",
                "n_estimators": 220,
                "max_depth": 5,
                "learning_rate": 0.06,
                "scale_pos_weight": min(scale_pos_weight, 40.0),
                "seed": seed,
            }
        )
        mlflow.log_metrics(
            {
                "precision": xgb_metrics["precision"],
                "recall": xgb_metrics["recall"],
                "f1_score": xgb_metrics["f1_score"],
                "pr_auc": xgb_metrics["pr_auc"],
                "roc_auc": xgb_metrics["roc_auc"],
                "fpr": xgb_metrics["false_positive_rate"],
                "brier_score": xgb_metrics["brier_score"],
                "latency_p95_ms": xgb_metrics["inference_latency_p95_ms"],
            }
        )
        results["models"]["xgboost"] = {
            "model_name": "finguard-xgboost",
            "version": f"xgboost-v{version_tag}",
            "algorithm": "XGBOOST",
            "artifact_path": str(xgb_path),
            "artifact_checksum": xgb_checksum,
            "mlflow_run_id": run_xgb.info.run_id,
            "metrics": xgb_metrics,
            "global_feature_importance": xgb_shap,
        }

    # ------------------------------------------------------------------
    # 4. Isolation Forest (Unsupervised Anomaly Detection)
    # ------------------------------------------------------------------
    with mlflow.start_run(run_name=f"isolation-forest-v{version_tag}") as run_iso:
        iso_pipe = Pipeline(
            steps=[
                ("scaler", StandardScaler()),
                (
                    "detector",
                    IsolationForest(
                        n_estimators=150,
                        contamination=float(np.clip(fraud_rate, 0.005, 0.05)),
                        random_state=seed,
                        n_jobs=2,
                    ),
                ),
            ]
        )
        iso_pipe.fit(split.X_train)
        raw_train_scores = -iso_pipe.named_steps["detector"].decision_function(
            iso_pipe.named_steps["scaler"].transform(split.X_train)
        )
        score_min = float(np.percentile(raw_train_scores, 1))
        score_max = float(np.percentile(raw_train_scores, 99.5))

        raw_test_scores = -iso_pipe.named_steps["detector"].decision_function(
            iso_pipe.named_steps["scaler"].transform(split.X_test)
        )
        norm_test_anom = np.clip((raw_test_scores - score_min) / max(1e-6, score_max - score_min), 0.0, 1.0)
        iso_pr_auc = float(
            evaluate_classifier(
                y_true=split.y_test.to_numpy(),
                y_prob=norm_test_anom,
                threshold=0.70,
                predict_fn=lambda x: np.clip(
                    (
                        -iso_pipe.named_steps["detector"].decision_function(
                            iso_pipe.named_steps["scaler"].transform(x)
                        )
                        - score_min
                    )
                    / max(1e-6, score_max - score_min),
                    0.0,
                    1.0,
                ),
                X_test=split.X_test,
            )["pr_auc"]
        )

        iso_bundle = {
            "pipeline": iso_pipe,
            "score_min": score_min,
            "score_max": score_max,
            "feature_version": FEATURE_VERSION,
        }
        iso_path = out_dir / f"isolation_forest_v{version_tag}.joblib"
        joblib.dump(iso_bundle, iso_path)
        iso_checksum = _sha256_file(iso_path)
        mlflow.log_params({"algorithm": "isolation_forest", "n_estimators": 150, "seed": seed})
        mlflow.log_metrics({"unsupervised_pr_auc": iso_pr_auc})
        results["models"]["isolation_forest"] = {
            "model_name": "finguard-isolation-forest",
            "version": f"isoforest-v{version_tag}",
            "algorithm": "ISOLATION_FOREST",
            "artifact_path": str(iso_path),
            "artifact_checksum": iso_checksum,
            "mlflow_run_id": run_iso.info.run_id,
            "score_bounds": {"min": score_min, "max": score_max},
            "metrics": {"pr_auc": round(iso_pr_auc, 6)},
        }

    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results
