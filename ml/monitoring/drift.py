"""ML feature drift & prediction distribution monitoring (PSI, KS statistic, missing features)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp

from ml.features.pipeline import CORE_FEATURE_NAMES


def compute_psi(
    expected_proportions: list[float], bin_edges: list[float], actual_values: np.ndarray
) -> float:
    """Compute Population Stability Index (PSI) for a single numerical feature."""
    if len(actual_values) == 0 or len(bin_edges) < 2:
        return 0.0
    counts, _ = np.histogram(actual_values, bins=bin_edges)
    actual_props = counts / max(1, len(actual_values))
    eps = 1e-6
    psi = 0.0
    for exp_p, act_p in zip(expected_proportions, actual_props, strict=False):
        e = max(float(exp_p), eps)
        a = max(float(act_p), eps)
        psi += (a - e) * np.log(a / e)
    return round(float(max(0.0, psi)), 6)


def compute_drift_report(
    *,
    reference_stats_path: str | Path,
    current_features_df: pd.DataFrame,
    current_probabilities: list[float],
    missing_feature_ratio: float = 0.0,
) -> dict[str, Any]:
    """Compare recent production/sandbox features against training baseline statistics."""
    ref_stats = json.loads(Path(reference_stats_path).read_text(encoding="utf-8"))
    per_feature: dict[str, dict[str, float]] = {}
    psi_scores: list[float] = []
    ks_scores: list[float] = []

    for col in CORE_FEATURE_NAMES:
        if col not in ref_stats or col not in current_features_df.columns:
            continue
        actual_vals = pd.to_numeric(current_features_df[col], errors="coerce").dropna().to_numpy(dtype=float)
        if len(actual_vals) < 5:
            continue
        psi_val = compute_psi(
            ref_stats[col]["expected_proportions"],
            ref_stats[col]["bin_edges"],
            actual_vals,
        )
        sample_ref = np.asarray(ref_stats[col].get("sample_values", []), dtype=float)
        ks_val = float(ks_2samp(sample_ref, actual_vals).statistic) if len(sample_ref) >= 5 else 0.0
        per_feature[col] = {
            "psi": round(psi_val, 6),
            "ks_statistic": round(ks_val, 6),
            "current_mean": round(float(np.mean(actual_vals)), 4),
            "reference_mean": float(ref_stats[col]["mean"]),
        }
        psi_scores.append(psi_val)
        ks_scores.append(ks_val)

    mean_psi = round(float(np.mean(psi_scores)) if psi_scores else 0.0, 6)
    max_psi = round(float(np.max(psi_scores)) if psi_scores else 0.0, 6)
    mean_ks = round(float(np.mean(ks_scores)) if ks_scores else 0.0, 6)
    pred_mean = round(float(np.mean(current_probabilities)) if current_probabilities else 0.0, 8)
    alert_triggered = bool(max_psi >= 0.25 or mean_psi >= 0.15 or missing_feature_ratio >= 0.20)

    return {
        "drift_score": max_psi,
        "psi_score": mean_psi,
        "ks_statistic": mean_ks,
        "missing_feature_ratio": round(float(missing_feature_ratio), 6),
        "prediction_mean": pred_mean,
        "alert_triggered": alert_triggered,
        "feature_drift": per_feature,
    }
