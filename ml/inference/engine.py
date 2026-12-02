"""Integrity-verified real-time ML inference and SHAP Explainable AI engine."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import shap
import xgboost as xgb

from app.core.config import get_settings
from app.core.telemetry import (
    MODEL_INFERENCE_DURATION_SECONDS,
    MODEL_MISSING_FEATURE_RATIO,
    MODEL_PREDICTION_DISTRIBUTION,
    MODEL_PREDICTION_ERRORS_TOTAL,
    get_logger,
)
from ml.features.pipeline import (
    CORE_FEATURE_NAMES,
    features_dict_to_dataframe,
)

logger = get_logger(__name__)

FEATURE_REASON_MAP: dict[str, str] = {
    "amount_minor": "ELEVATED_TRANSACTION_AMOUNT",
    "amount_to_average_ratio": "UNUSUAL_AMOUNT_RATIO",
    "transaction_count_1h": "HIGH_1H_VELOCITY",
    "transaction_count_24h": "HIGH_24H_VELOCITY",
    "total_amount_24h": "ELEVATED_24H_VOLUME",
    "device_seen_before": "UNFAMILIAR_DEVICE_SIGNAL",
    "beneficiary_seen_before": "UNFAMILIAR_BENEFICIARY_SIGNAL",
    "account_age_days": "YOUNG_ACCOUNT_AGE",
    "hours_since_last_transaction": "IRREGULAR_ACTIVITY_GAP",
    "failed_transaction_count": "PRIOR_FAILURE_HISTORY",
    "channel_risk_score": "HIGH_RISK_CHANNEL",
    "historical_anomaly_score": "HISTORICAL_ANOMALY_PATTERN",
}


@dataclass(frozen=True)
class ModelInferenceResult:
    available: bool
    model_version: str
    fraud_probability: float | None
    anomaly_score: float | None
    inference_latency_ms: float
    shap_contributions: dict[str, float]
    top_reason_codes: list[str]
    error: str | None = None


def verify_artifact_checksum(path: Path, expected_sha256: str) -> bool:
    if not path.exists():
        return False
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower() == expected_sha256.lower()


class FraudMLInferenceEngine:
    """Thread-safe ML model registry loader with SHA-256 verification and SHAP explanations."""

    def __init__(self, artifacts_dir: str | Path | None = None) -> None:
        settings = get_settings()
        configured = Path(artifacts_dir or settings.ML_ARTIFACTS_DIR).resolve()
        if not (configured / "manifest.json").exists():
            repo_default = (Path(__file__).resolve().parents[1] / "artifacts").resolve()
            if (repo_default / "manifest.json").exists():
                configured = repo_default
        self.artifacts_dir = configured
        self._lock = threading.Lock()
        self._loaded = False
        self._active_version: str = "unloaded"
        self._active_algorithm: str = "XGBOOST"
        self._classifier: Any = None
        self._explainer: Any = None
        self._iso_bundle: dict[str, Any] | None = None
        self._manifest: dict[str, Any] | None = None

    def _resolve_artifact_path(self, raw_path: str) -> Path:
        """Resolve an artifact path portably across Windows and Linux Docker hosts."""
        candidate = Path(raw_path)
        if candidate.exists():
            return candidate
        basename = raw_path.replace("\\", "/").rsplit("/", 1)[-1]
        return (self.artifacts_dir / basename).resolve()

    def resolve_reference_stats_path(self) -> Path | None:
        manifest = self.get_manifest() or {}
        raw = manifest.get("reference_stats_path")
        if not isinstance(raw, str) or not raw:
            return None
        resolved = self._resolve_artifact_path(raw)
        return resolved if resolved.exists() else None

    def load_from_manifest(self, preferred_model_key: str = "xgboost") -> bool:
        """Load checksum-verified active supervised model + Isolation Forest from manifest.json."""
        with self._lock:
            manifest_path = self.artifacts_dir / "manifest.json"
            if not manifest_path.exists():
                self._loaded = False
                return False

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self._manifest = manifest
            models_cfg = manifest.get("models", {})
            sup_cfg = models_cfg.get(preferred_model_key)
            if not sup_cfg:
                self._loaded = False
                return False

            sup_path = self._resolve_artifact_path(str(sup_cfg["artifact_path"]))

            if not verify_artifact_checksum(sup_path, sup_cfg["artifact_checksum"]):
                logger.error("ml_artifact_checksum_mismatch", path=str(sup_path))
                self._loaded = False
                return False

            algo = sup_cfg["algorithm"]
            if algo == "XGBOOST":
                clf = xgb.XGBClassifier()
                clf.load_model(str(sup_path))
                clf.set_params(n_jobs=1)
                self._classifier = clf
                self._explainer = shap.TreeExplainer(clf)
            else:
                clf = joblib.load(sup_path)
                if hasattr(clf, "set_params") and "n_jobs" in clf.get_params():
                    clf.set_params(n_jobs=1)
                self._classifier = clf
                if algo == "RANDOM_FOREST":
                    self._explainer = shap.TreeExplainer(clf)
                else:
                    self._explainer = None

            self._active_version = sup_cfg["version"]
            self._active_algorithm = algo

            iso_cfg = models_cfg.get("isolation_forest")
            if iso_cfg:
                iso_path = self._resolve_artifact_path(str(iso_cfg["artifact_path"]))
                if verify_artifact_checksum(iso_path, iso_cfg["artifact_checksum"]):
                    iso_bundle = joblib.load(iso_path)
                    det = iso_bundle["pipeline"].named_steps.get("detector")
                    if det is not None and hasattr(det, "set_params"):
                        det.set_params(n_jobs=1)
                    self._iso_bundle = iso_bundle

            self._loaded = True
            # Warm up model + SHAP explainer once so live requests do not pay cold-start overhead
            try:
                warm_df = features_dict_to_dataframe({})
                self._classifier.predict_proba(warm_df)
                if self._explainer is not None:
                    self._explainer.shap_values(warm_df)
                if self._iso_bundle is not None:
                    pipe = self._iso_bundle["pipeline"]
                    pipe.named_steps["detector"].decision_function(
                        pipe.named_steps["scaler"].transform(warm_df)
                    )
            except Exception as exc:
                logger.warning("ml_warmup_warning", error=str(exc))
            return True

    def is_ready(self) -> bool:
        if not self._loaded:
            self.load_from_manifest()
        return self._loaded

    @property
    def active_version(self) -> str:
        return self._active_version

    def get_manifest(self) -> dict[str, Any] | None:
        if self._manifest is None:
            manifest_path = self.artifacts_dir / "manifest.json"
            if manifest_path.exists():
                self._manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        return self._manifest

    def predict(
        self, features: dict[str, float], *, missing_feature_count: int = 0
    ) -> ModelInferenceResult:
        if not self.is_ready() or self._classifier is None:
            return ModelInferenceResult(
                available=False,
                model_version="unavailable",
                fraud_probability=None,
                anomaly_score=None,
                inference_latency_ms=0.0,
                shap_contributions={},
                top_reason_codes=[],
                error="No integrity-verified ML model artifact is currently loaded.",
            )

        t0 = time.perf_counter()
        try:
            df = features_dict_to_dataframe(features)
            prob = float(self._classifier.predict_proba(df)[0, 1])
            prob = float(np.clip(prob, 0.0, 1.0))

            anom_score = 0.0
            if self._iso_bundle is not None:
                pipe = self._iso_bundle["pipeline"]
                raw = float(
                    -pipe.named_steps["detector"].decision_function(
                        pipe.named_steps["scaler"].transform(df)
                    )[0]
                )
                s_min = float(self._iso_bundle["score_min"])
                s_max = float(self._iso_bundle["score_max"])
                anom_score = round(
                    float(np.clip((raw - s_min) / max(1e-6, s_max - s_min), 0.0, 1.0) * 100.0),
                    2,
                )

            shap_dict: dict[str, float] = {}
            if self._explainer is not None:
                raw_shap = self._explainer.shap_values(df)
                if isinstance(raw_shap, list):
                    vec = np.asarray(raw_shap[-1])[0]
                elif np.asarray(raw_shap).ndim == 3:
                    vec = np.asarray(raw_shap)[0, :, 1]
                else:
                    vec = np.asarray(raw_shap)[0]
                shap_dict = {
                    col: round(float(vec[i]), 6) for i, col in enumerate(CORE_FEATURE_NAMES)
                }
            elif self._active_algorithm == "LOGISTIC_REGRESSION":
                scaler = self._classifier.named_steps["scaler"]
                lr = self._classifier.named_steps["classifier"]
                scaled = scaler.transform(df)[0]
                coefs = lr.coef_[0]
                shap_dict = {
                    col: round(float(scaled[i] * coefs[i]), 6)
                    for i, col in enumerate(CORE_FEATURE_NAMES)
                }

            top_drivers = sorted(
                [(k, v) for k, v in shap_dict.items() if v > 0.05],
                key=lambda kv: kv[1],
                reverse=True,
            )[:4]
            reason_codes = [FEATURE_REASON_MAP[k] for k, _ in top_drivers if k in FEATURE_REASON_MAP]

            elapsed_sec = time.perf_counter() - t0
            elapsed_ms = round(elapsed_sec * 1000.0, 3)

            MODEL_INFERENCE_DURATION_SECONDS.labels(
                model_name=self._active_algorithm.lower(),
                model_version=self._active_version,
            ).observe(elapsed_sec)
            MODEL_PREDICTION_DISTRIBUTION.labels(model_version=self._active_version).observe(prob)
            MODEL_MISSING_FEATURE_RATIO.labels(model_version=self._active_version).set(
                missing_feature_count / max(1, len(CORE_FEATURE_NAMES))
            )

            return ModelInferenceResult(
                available=True,
                model_version=self._active_version,
                fraud_probability=round(prob, 8),
                anomaly_score=anom_score,
                inference_latency_ms=elapsed_ms,
                shap_contributions=shap_dict,
                top_reason_codes=reason_codes,
            )
        except Exception as exc:
            MODEL_PREDICTION_ERRORS_TOTAL.labels(
                model_version=self._active_version,
                error_type=type(exc).__name__,
            ).inc()
            logger.error("ml_inference_error", error=str(exc))
            return ModelInferenceResult(
                available=False,
                model_version=self._active_version,
                fraud_probability=None,
                anomaly_score=None,
                inference_latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
                shap_contributions={},
                top_reason_codes=[],
                error=str(exc),
            )


_inference_engine: FraudMLInferenceEngine | None = None


def get_inference_engine() -> FraudMLInferenceEngine:
    global _inference_engine
    if _inference_engine is None:
        _inference_engine = FraudMLInferenceEngine()
        _inference_engine.load_from_manifest()
    return _inference_engine
