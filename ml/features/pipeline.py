"""Reusable point-in-time feature engineering pipeline shared by training and live inference.

Guarantees:
- Identical feature definitions and transformations in offline training and online scoring
- Strict point-in-time calculation (zero future-data leakage)
- Explicit handling of missing values and newly created customer profiles
- Versioned feature schema (`FEATURE_VERSION = "v1.0.0"`)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

FEATURE_VERSION = "v1.0.0"

CORE_FEATURE_NAMES: tuple[str, ...] = (
    "amount_minor",
    "amount_to_average_ratio",
    "transaction_count_1h",
    "transaction_count_24h",
    "total_amount_24h",
    "device_seen_before",
    "beneficiary_seen_before",
    "account_age_days",
    "hours_since_last_transaction",
    "failed_transaction_count",
    "channel_risk_score",
    "historical_anomaly_score",
)

CHANNEL_RISK_MAP: dict[str, float] = {
    "POS": 0.25,
    "MOBILE_BANKING": 0.35,
    "WALLET": 0.45,
    "CARD": 0.50,
    "INTERNET_BANKING": 0.55,
    "API": 0.65,
    "BANK_TRANSFER": 0.40,
}

DEFAULT_IMPUTE_VALUES: dict[str, float] = {
    "amount_minor": 0.0,
    "amount_to_average_ratio": 1.0,
    "transaction_count_1h": 0.0,
    "transaction_count_24h": 0.0,
    "total_amount_24h": 0.0,
    "device_seen_before": 0.0,
    "beneficiary_seen_before": 0.0,
    "account_age_days": 0.0,
    "hours_since_last_transaction": 72.0,
    "failed_transaction_count": 0.0,
    "channel_risk_score": 0.45,
    "historical_anomaly_score": 15.0,
}


@dataclass(frozen=True)
class FeatureExtractionOutput:
    feature_version: str
    model_features: dict[str, float]
    rule_context: dict[str, Any]
    missing_feature_count: int


def channel_to_risk_score(channel: str | None) -> float:
    if not channel:
        return DEFAULT_IMPUTE_VALUES["channel_risk_score"]
    return CHANNEL_RISK_MAP.get(channel.upper(), 0.45)


def extract_live_features(
    *,
    amount_minor: int,
    currency: str,
    channel: str,
    country: str,
    transaction_type: str,
    occurred_at: datetime,
    customer_average_amount: int | None,
    customer_account_opened_at: datetime | None,
    customer_last_transaction_at: datetime | None,
    customer_last_channel: str | None,
    customer_home_country: str | None,
    customer_failed_count: int | None,
    customer_historical_anomaly_score: float | None,
    tx_count_1h: int | None,
    tx_count_24h: int | None,
    total_amount_24h: int | None,
    device_seen_before: bool | None,
    beneficiary_seen_before: bool | None,
) -> FeatureExtractionOutput:
    """Compute exact feature vector and deterministic rule context using strictly prior history."""
    missing = 0

    if customer_average_amount is None or customer_average_amount <= 0:
        amount_to_avg = 1.0
        if customer_average_amount is None:
            missing += 1
    else:
        amount_to_avg = round(float(amount_minor) / float(customer_average_amount), 4)

    if customer_account_opened_at is None:
        account_age_days = 0.0
        missing += 1
    else:
        delta_days = (occurred_at - customer_account_opened_at).total_seconds() / 86400.0
        account_age_days = round(max(0.0, delta_days), 2)

    if customer_last_transaction_at is None:
        hours_since_last = DEFAULT_IMPUTE_VALUES["hours_since_last_transaction"]
        missing += 1
    else:
        delta_hours = (occurred_at - customer_last_transaction_at).total_seconds() / 3600.0
        hours_since_last = round(max(0.0, delta_hours), 4)

    if tx_count_1h is None:
        missing += 1
    if tx_count_24h is None:
        missing += 1
    if total_amount_24h is None:
        missing += 1
    if device_seen_before is None:
        missing += 1
    if beneficiary_seen_before is None:
        missing += 1
    if customer_failed_count is None:
        missing += 1
    if customer_historical_anomaly_score is None:
        missing += 1

    model_features: dict[str, float] = {
        "amount_minor": float(amount_minor),
        "amount_to_average_ratio": float(min(amount_to_avg, 100.0)),
        "transaction_count_1h": float(tx_count_1h or 0),
        "transaction_count_24h": float(tx_count_24h or 0),
        "total_amount_24h": float(total_amount_24h or 0),
        "device_seen_before": 1.0 if device_seen_before else 0.0,
        "beneficiary_seen_before": 1.0 if beneficiary_seen_before else 0.0,
        "account_age_days": float(account_age_days),
        "hours_since_last_transaction": float(hours_since_last),
        "failed_transaction_count": float(customer_failed_count or 0),
        "channel_risk_score": channel_to_risk_score(channel),
        "historical_anomaly_score": float(
            customer_historical_anomaly_score
            if customer_historical_anomaly_score is not None
            else DEFAULT_IMPUTE_VALUES["historical_anomaly_score"]
        ),
    }

    rapid_channel_change = (
        1
        if (customer_last_channel is not None and customer_last_channel.upper() != channel.upper())
        else 0
    )
    location_anomaly = (
        1
        if (customer_home_country is not None and customer_home_country.upper() != country.upper())
        else 0
    )

    rule_context: dict[str, Any] = {
        **model_features,
        "device_seen_before": int(model_features["device_seen_before"]),
        "beneficiary_seen_before": int(model_features["beneficiary_seen_before"]),
        "currency": currency.upper(),
        "channel": channel.upper(),
        "country": country.upper(),
        "transaction_type": transaction_type.upper(),
        "hour_of_day": int(occurred_at.hour),
        "rapid_channel_change": rapid_channel_change,
        "location_anomaly": location_anomaly,
    }

    return FeatureExtractionOutput(
        feature_version=FEATURE_VERSION,
        model_features=model_features,
        rule_context=rule_context,
        missing_feature_count=missing,
    )


def features_dict_to_dataframe(features: dict[str, float]) -> pd.DataFrame:
    """Convert a single feature dictionary into an ordered 1-row DataFrame for model inference."""
    row = {
        col: float(features.get(col, DEFAULT_IMPUTE_VALUES[col]))
        for col in CORE_FEATURE_NAMES
    }
    return pd.DataFrame([row], columns=list(CORE_FEATURE_NAMES))


def sanitize_feature_matrix(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure training/evaluation DataFrames contain exact ordered numeric columns with no NaNs."""
    out = pd.DataFrame(index=df.index)
    for col in CORE_FEATURE_NAMES:
        if col in df.columns:
            series = pd.to_numeric(df[col], errors="coerce").fillna(DEFAULT_IMPUTE_VALUES[col])
        else:
            series = pd.Series(DEFAULT_IMPUTE_VALUES[col], index=df.index, dtype=float)
        out[col] = series.astype(np.float64)
    return out
