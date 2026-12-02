"""Chronological train/validation/test splitting with strict zero-leakage guarantees."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from ml.features.pipeline import CORE_FEATURE_NAMES, sanitize_feature_matrix


@dataclass(frozen=True)
class ChronologicalSplit:
    X_train: pd.DataFrame
    y_train: pd.Series
    X_val: pd.DataFrame
    y_val: pd.Series
    X_test: pd.DataFrame
    y_test: pd.Series
    train_end: pd.Timestamp
    val_end: pd.Timestamp


def chronological_train_val_test_split(
    df: pd.DataFrame,
    *,
    train_ratio: float = 0.70,
    val_ratio: float = 0.15,
) -> ChronologicalSplit:
    """Sort strictly by occurred_at and split into non-overlapping temporal slices."""
    if not (0.5 <= train_ratio < 0.9) or not (0.05 <= val_ratio <= 0.3):
        raise ValueError("Invalid chronological split ratios.")
    ordered = df.sort_values("occurred_at", ascending=True).reset_index(drop=True)
    n = len(ordered)
    if n < 100:
        raise ValueError(f"Dataset too small for chronological split: {n} rows.")

    train_cut = int(n * train_ratio)
    val_cut = int(n * (train_ratio + val_ratio))

    train_df = ordered.iloc[:train_cut]
    val_df = ordered.iloc[train_cut:val_cut]
    test_df = ordered.iloc[val_cut:]

    assert train_df["occurred_at"].max() <= val_df["occurred_at"].min(), "Temporal leakage: train > val"
    assert val_df["occurred_at"].max() <= test_df["occurred_at"].min(), "Temporal leakage: val > test"

    return ChronologicalSplit(
        X_train=sanitize_feature_matrix(train_df[list(CORE_FEATURE_NAMES)]),
        y_train=train_df["is_fraud"].astype(int).reset_index(drop=True),
        X_val=sanitize_feature_matrix(val_df[list(CORE_FEATURE_NAMES)]),
        y_val=val_df["is_fraud"].astype(int).reset_index(drop=True),
        X_test=sanitize_feature_matrix(test_df[list(CORE_FEATURE_NAMES)]),
        y_test=test_df["is_fraud"].astype(int).reset_index(drop=True),
        train_end=pd.Timestamp(train_df["occurred_at"].max()),
        val_end=pd.Timestamp(val_df["occurred_at"].max()),
    )
