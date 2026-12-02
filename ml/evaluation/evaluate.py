"""Comprehensive fraud ML evaluation metrics, threshold optimization & latency benchmarking."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)


def select_validation_threshold(
    y_val: np.ndarray,
    val_probs: np.ndarray,
    *,
    max_fpr: float = 0.02,
) -> float:
    """Select decision threshold strictly on validation set maximizing recall under FPR bound."""
    best_threshold = 0.50
    best_score = -1.0
    for thr in np.linspace(0.05, 0.95, 91):
        preds = (val_probs >= thr).astype(int)
        tn, fp, fn, tp = confusion_matrix(y_val, preds, labels=[0, 1]).ravel()
        fpr = fp / max(1, fp + tn)
        rec = tp / max(1, tp + fn)
        prec = tp / max(1, tp + fp)
        if fpr <= max_fpr:
            objective = rec + 0.25 * prec
            if objective > best_score:
                best_score = objective
                best_threshold = float(thr)
    return round(best_threshold, 4)


def benchmark_single_row_latency(
    predict_fn: Callable[[pd.DataFrame], np.ndarray],
    X_sample: pd.DataFrame,
    n_iterations: int = 100,
) -> dict[str, float]:
    """Measure real single-transaction inference latency (p50, p95, mean in ms)."""
    latencies_ms: list[float] = []
    n_rows = len(X_sample)
    for i in range(min(n_iterations, n_rows)):
        row_df = X_sample.iloc[[i]]
        t0 = time.perf_counter()
        predict_fn(row_df)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(elapsed_ms)
    arr = np.array(latencies_ms, dtype=float)
    return {
        "inference_latency_mean_ms": round(float(np.mean(arr)), 3),
        "inference_latency_p50_ms": round(float(np.percentile(arr, 50)), 3),
        "inference_latency_p95_ms": round(float(np.percentile(arr, 95)), 3),
    }


def evaluate_classifier(
    *,
    y_true: np.ndarray,
    y_prob: np.ndarray,
    threshold: float,
    predict_fn: Callable[[pd.DataFrame], np.ndarray],
    X_test: pd.DataFrame,
    fn_cost_ngn: float = 250_000.0,
    fp_cost_ngn: float = 5_000.0,
    baseline_pr_auc: float | None = None,
) -> dict[str, Any]:
    """Compute all Section 15.3 metrics honestly without relying on accuracy."""
    y_pred = (y_prob >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    fpr = float(fp / max(1, fp + tn))
    rec = float(recall_score(y_true, y_pred, zero_division=0))
    prec = float(precision_score(y_true, y_pred, zero_division=0))
    f1 = float(f1_score(y_true, y_pred, zero_division=0))
    pr_auc = float(average_precision_score(y_true, y_prob))
    roc_auc = float(roc_auc_score(y_true, y_prob)) if len(np.unique(y_true)) > 1 else 0.0
    brier = float(brier_score_loss(y_true, y_prob))

    expected_fraud_cost = float((fn * fn_cost_ngn) + (fp * fp_cost_ngn))
    latency = benchmark_single_row_latency(predict_fn, X_test, n_iterations=100)

    pr_auc_beats_baseline = True if baseline_pr_auc is None else (pr_auc >= baseline_pr_auc)
    promotion_gate_passed = (
        rec >= 0.85
        and fpr <= 0.02
        and pr_auc_beats_baseline
        and latency["inference_latency_p95_ms"] < 100.0
    )

    return {
        "threshold": threshold,
        "precision": round(prec, 6),
        "recall": round(rec, 6),
        "f1_score": round(f1, 6),
        "pr_auc": round(pr_auc, 6),
        "roc_auc": round(roc_auc, 6),
        "false_positive_rate": round(fpr, 6),
        "brier_score": round(brier, 6),
        "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
        "expected_fraud_cost_ngn": round(expected_fraud_cost, 2),
        **latency,
        "promotion_gate_passed": bool(promotion_gate_passed),
    }
